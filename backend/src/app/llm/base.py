"""What every model provider has in common. Nothing here knows about OpenAI."""

from collections.abc import AsyncGenerator, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from http import HTTPStatus
from typing import Any, Literal, Protocol

from app.core.exceptions import AppError

DEFAULT_MAX_OUTPUT_TOKENS = 1000


@dataclass(frozen=True)
class ImageInput:
    """A JPEG image. Its size decides what it costs, and not the number of bytes."""

    jpeg: bytes = field(repr=False)
    width: int
    height: int


@dataclass(frozen=True)
class ToolSpec:
    """A function that the model may ask us to call. The model itself runs nothing.

    The model reads all three fields. So they are a part of the prompt, and they are paid
    as input tokens with every call.
    """

    name: str
    description: str  # tells the model when to use it
    parameters: Mapping[str, Any]  # a JSON Schema of the arguments


@dataclass(frozen=True)
class ToolCall:
    """The model asks for one tool. Whoever runs it must check the name and the arguments."""

    id: str  # chosen by the model. The message with the result names it
    name: str
    # JSON as the model wrote it. It can be invalid, and it can hold private text.
    arguments: str = field(repr=False)


@dataclass(frozen=True)
class ChatMessage:
    role: Literal["system", "user", "assistant", "tool"]
    content: str = field(repr=False)  # private text must not reach a log by accident
    images: tuple[ImageInput, ...] = ()  # only for the role "user"
    # Only for the role "assistant": the tools that the model asked for in this message.
    tool_calls: tuple[ToolCall, ...] = ()
    # Only for the role "tool", and required there: the call that `content` is the result of.
    tool_call_id: str | None = None

    def __post_init__(self) -> None:
        """A wrong combination is a mistake in our code. OpenAI would refuse it later."""
        if (self.role == "tool") != (self.tool_call_id is not None):
            raise ValueError('Exactly the messages with the role "tool" have a tool_call_id')
        if self.tool_calls and self.role != "assistant":
            raise ValueError('Only a message with the role "assistant" can have tool_calls')


@dataclass(frozen=True)
class TokenUsage:
    """Token counts of one call. The cache counts are parts of input_tokens."""

    input_tokens: int
    output_tokens: int  # includes hidden reasoning tokens, which are paid too
    cached_tokens: int = 0  # read from OpenAI's prompt cache: cheaper
    cache_write_tokens: int = 0  # saved to that cache: slightly more expensive


@dataclass(frozen=True)
class Price:
    """US dollars per one million tokens."""

    input: Decimal
    cached_input: Decimal
    cache_write: Decimal
    output: Decimal


@dataclass(frozen=True)
class LLMResult:
    text: str = field(repr=False)
    usage: TokenUsage
    finish_reason: str  # "stop" is normal, "length" means the answer was cut off
    # Earlier attempts of this call that failed, but may still be billed. `usage` is only
    # about the attempt that worked.
    uncertain_attempts: int = 0
    # The tools that the model asks for instead of answering, or in addition to its text.
    # Empty if no tools were offered.
    tool_calls: tuple[ToolCall, ...] = ()


@dataclass(frozen=True)
class StreamStarted:
    """The first event of a stream. From here on, the call is not repeated."""

    uncertain_attempts: int  # as in LLMResult


@dataclass(frozen=True)
class StreamFinished:
    """The last event of a stream."""

    finish_reason: str  # as in LLMResult
    usage: TokenUsage | None  # None if the model did not say what the call used


@dataclass(frozen=True)
class EmbeddingResult:
    """One vector per text, in the same order. Similar texts have similar vectors."""

    vectors: list[list[float]] = field(repr=False)
    usage: TokenUsage
    uncertain_attempts: int = 0  # as in LLMResult


@dataclass(frozen=True)
class TranscriptionResult:
    """What is said in a sound file. Empty if nobody speaks."""

    text: str = field(repr=False)
    seconds: Decimal | None  # what we pay for. None if the model did not say it
    uncertain_attempts: int = 0  # as in LLMResult


class NamedModel(Protocol):
    """What a usage row says about a model."""

    @property
    def name(self) -> str: ...

    @property
    def model(self) -> str: ...


class PaidModel(NamedModel, Protocol):
    """A model that is paid per token."""

    @property
    def price(self) -> Price: ...

    @property
    def max_attempts(self) -> int:
        """How often one call may ask the model, and so be billed."""
        ...


class LLMProvider(PaidModel, Protocol):
    """A model we can ask. OpenAI now, the local model in Phase 7."""

    def highest_image_tokens(self, image: ImageInput) -> int:
        """A number of input tokens that this image cannot exceed."""
        ...

    def expected_image_tokens(self, image: ImageInput) -> int:
        """About the number of input tokens that this image will need."""
        ...

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        max_output_tokens: int,
        tools: Sequence[ToolSpec] = (),
        max_attempts: int | None = None,
    ) -> LLMResult:
        """Return the model's answer, or raise an LLMError.

        With `tools`, the answer can be a request to call some of them: see
        LLMResult.tool_calls. A provider that cannot do this raises an LLMError.
        `max_attempts` can only lower the number of attempts of the provider, never raise it.
        """
        ...

    def stream(
        self, messages: Sequence[ChatMessage], *, max_output_tokens: int
    ) -> AsyncGenerator[StreamStarted | str | StreamFinished]:
        """Yield StreamStarted, then pieces of text, then StreamFinished.

        Raises an LLMError. Always close it with aclosing(), or the model goes on writing.
        """
        ...


class EmbeddingProvider(PaidModel, Protocol):
    """A model that turns text into vectors."""

    async def embed(self, texts: Sequence[Sequence[int]]) -> EmbeddingResult:
        """Each text is a list of token numbers. Raises an LLMError."""
        ...


class TranscriptionProvider(NamedModel, Protocol):
    """A model that writes down what is said."""

    @property
    def price_per_minute(self) -> Decimal: ...

    @property
    def max_attempts(self) -> int: ...

    async def transcribe(self, wav: bytes) -> TranscriptionResult:
        """Raises an LLMError."""
        ...


class LLMError(AppError):
    """The call failed, and trying again would not help."""

    status_code = HTTPStatus.BAD_GATEWAY
    code = "llm_error"

    def __init__(self, message: str, *, uncertain_attempts: int) -> None:
        """`uncertain_attempts`: how many attempts may be billed, although all failed."""
        super().__init__(message)
        self.uncertain_attempts = uncertain_attempts


class LLMUnavailableError(LLMError):
    """The model could not be reached or is overloaded, even after several attempts."""

    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    code = "llm_unavailable"
