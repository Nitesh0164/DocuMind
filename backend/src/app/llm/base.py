"""What every model provider has in common. Nothing here knows about OpenAI."""

from collections.abc import AsyncGenerator, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from http import HTTPStatus
from typing import Literal, Protocol

from app.core.exceptions import AppError

DEFAULT_MAX_OUTPUT_TOKENS = 1000


@dataclass(frozen=True)
class ImageInput:
    """A JPEG image. Its size decides what it costs, and not the number of bytes."""

    jpeg: bytes = field(repr=False)
    width: int
    height: int


@dataclass(frozen=True)
class ChatMessage:
    role: Literal["system", "user", "assistant"]
    content: str = field(repr=False)  # private text must not reach a log by accident
    images: tuple[ImageInput, ...] = ()  # only for the role "user"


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
        self, messages: Sequence[ChatMessage], *, max_output_tokens: int
    ) -> LLMResult:
        """Return the model's answer, or raise an LLMError."""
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
