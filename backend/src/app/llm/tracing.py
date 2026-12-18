"""Sends a record of each model call to Langfuse, a website for inspecting them.

Tracing is an extra: if it fails, we log that, and the user still gets the answer.
"""

from collections.abc import Sequence
from decimal import Decimal
from math import ceil
from typing import Any, Literal
from uuid import UUID

from langfuse import (
    Langfuse,
    LangfuseEmbedding,
    LangfuseGeneration,
    LangfuseTool,
    propagate_attributes,
)
from structlog.contextvars import get_contextvars

from app.core.config import Settings
from app.core.logging import get_logger
from app.llm.base import (
    ChatMessage,
    EmbeddingResult,
    LLMProvider,
    LLMResult,
    NamedModel,
    TranscriptionResult,
)

logger = get_logger(__name__)


def create_langfuse_client(settings: Settings) -> Langfuse | None:
    """Return None when no keys are set. Then nothing is ever sent."""
    if settings.langfuse_public_key is None or settings.langfuse_secret_key is None:
        return None
    return Langfuse(
        public_key=settings.langfuse_public_key,
        secret_key=settings.langfuse_secret_key.get_secret_value(),
        base_url=str(settings.langfuse_host).rstrip("/"),
    )


class LLMTrace:
    """The record of one call. End it with finish() or fail(). Neither raises an error."""

    def __init__(
        self,
        generation: LangfuseGeneration | LangfuseEmbedding | LangfuseTool | None,
        *,
        capture_content: bool,
    ) -> None:
        self._generation = generation
        self._capture_content = capture_content

    def finish(self, result: LLMResult, cost: Decimal) -> None:
        usage = result.usage
        self._end(
            output=result.text if self._capture_content else None,
            metadata={
                "finish_reason": result.finish_reason,
                # Only the names. The arguments can hold private text.
                "tools_asked": [call.name for call in result.tool_calls],
            },
            # Langfuse adds these up, so each token may be in only one group.
            usage_details={
                "input": usage.input_tokens - usage.cached_tokens - usage.cache_write_tokens,
                "input_cached_tokens": usage.cached_tokens,
                "input_cache_write_tokens": usage.cache_write_tokens,
                "output": usage.output_tokens,
            },
            cost_details={"total": float(cost)},  # only for display
        )

    def finish_embedding(self, result: EmbeddingResult, cost: Decimal) -> None:
        self._end(
            usage_details={"input": result.usage.input_tokens},
            cost_details={"total": float(cost)},
        )

    def finish_transcription(self, result: TranscriptionResult, cost: Decimal) -> None:
        self._end(
            output=result.text if self._capture_content else None,
            usage_details={"input_audio_seconds": ceil(result.seconds or 0)},
            cost_details={"total": float(cost)},
        )

    def finish_tool(self, *, ok: bool, reason: str, result_bytes: int, sources: int) -> None:
        """`reason` is one of our own words, such as "done" or "timeout"."""
        self._end(
            level="DEFAULT" if ok else "WARNING",
            metadata={"ok": ok, "reason": reason, "result_bytes": result_bytes, "sources": sources},
        )

    def fail(self, reason: str) -> None:
        self._end(level="ERROR", status_message=reason)

    def _end(self, **details: Any) -> None:  # noqa: ANN401
        if self._generation is None:
            return
        try:
            self._generation.update(**details)
            self._generation.end()
        except Exception as error:
            logger.warning("llm_trace_failed", error_type=type(error).__name__)


class LLMTracer:
    """Records calls. A background thread of Langfuse sends them, so nobody waits."""

    def __init__(self, client: Langfuse | None, *, capture_content: bool) -> None:
        self._client = client
        self._capture_content = capture_content

    def start(
        self,
        provider: LLMProvider,
        messages: Sequence[ChatMessage],
        *,
        operation: str,
        user_id: UUID | None,
        prompt_label: str | None,
        max_output_tokens: int,
    ) -> LLMTrace:
        return self._start(
            provider,
            operation=operation,
            user_id=user_id,
            kind="generation",
            metadata={"prompt": prompt_label},
            model_parameters={"max_output_tokens": max_output_tokens},
            input=self._readable(messages) if self._capture_content else None,
        )

    def start_embedding(
        self, provider: NamedModel, *, texts: int, operation: str, user_id: UUID | None
    ) -> LLMTrace:
        """Records only how many texts there are, never their content."""
        return self._start(
            provider,
            operation=operation,
            user_id=user_id,
            kind="embedding",
            metadata={"texts": texts},
        )

    def start_transcription(
        self, provider: NamedModel, *, seconds: float, operation: str, user_id: UUID
    ) -> LLMTrace:
        """Langfuse never gets the sound itself."""
        return self._start(
            provider,
            operation=operation,
            user_id=user_id,
            kind="generation",
            metadata={"seconds": seconds},
        )

    def start_tool(self, name: str, *, user_id: UUID) -> LLMTrace:
        """Records that the agent ran one of our tools, and later how it ended.

        Never the arguments or the result: both can quote private documents.
        """
        return self._start(None, operation=name, user_id=user_id, kind="tool", metadata={})

    def _start(
        self,
        provider: NamedModel | None,
        *,
        operation: str,
        user_id: UUID | None,
        kind: Literal["generation", "embedding", "tool"],
        metadata: dict[str, Any],
        **details: Any,  # noqa: ANN401
    ) -> LLMTrace:
        if self._client is None:
            return LLMTrace(None, capture_content=False)
        context = get_contextvars()
        if provider is not None:
            details["model"] = provider.model
            metadata = metadata | {"provider": provider.name}
        try:
            with propagate_attributes(
                user_id=str(user_id) if user_id else None,
                # All calls for one answer have the same ID. Langfuse shows them together.
                session_id=context.get("execution_id"),
                trace_name=operation,
            ):
                generation = self._client.start_observation(
                    name=operation,
                    as_type=kind,
                    **details,
                    # Finds the matching log lines.
                    metadata=metadata | {"request_id": context.get("request_id")},
                )
        except Exception as error:
            logger.warning("llm_trace_failed", error_type=type(error).__name__)
            return LLMTrace(None, capture_content=False)
        return LLMTrace(generation, capture_content=self._capture_content)

    @staticmethod
    def _readable(messages: Sequence[ChatMessage]) -> list[dict[str, str]]:
        return [{"role": message.role, "content": message.content} for message in messages]

    def close(self) -> None:
        """Send what is still waiting. This blocks, so call it in a thread."""
        if self._client is not None:
            self._client.shutdown()
