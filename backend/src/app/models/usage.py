"""One row per model call that cost money, or may have, and one per answer from the cache.

Source of all cost reports.
"""

from decimal import Decimal
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Index, Numeric, String, false
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin, IdMixin


# A row for a chat answer that came from the answer cache. No model was asked, so its cost
# is always 0. It is there so that reports can count what the cache saved.
CACHE_HIT_OPERATION = "chat_cached"
CACHE_PROVIDER = "cache"


class UsageLog(IdMixin, CreatedAtMixin, Base):
    __tablename__ = "usage_logs"
    __table_args__ = (
        CheckConstraint("input_tokens >= 0", name="input_tokens_not_negative"),
        CheckConstraint("output_tokens >= 0", name="output_tokens_not_negative"),
        CheckConstraint("cost_usd >= 0", name="cost_usd_not_negative"),
        CheckConstraint("latency_ms >= 0", name="latency_ms_not_negative"),
        CheckConstraint("audio_seconds > 0", name="audio_seconds_positive"),
        Index(None, "user_id", "created_at"),  # one user's cost today
        Index(None, "created_at"),  # everyone's cost per day
    )

    # SET NULL: when a user is deleted the row stays, without a name, so totals stay right.
    user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    operation: Mapped[str] = mapped_column(String(50))  # e.g. "chat" or "embedding"
    provider: Mapped[str] = mapped_column(String(50))  # e.g. "openai"
    model: Mapped[str] = mapped_column(String(100))
    input_tokens: Mapped[int]
    output_tokens: Mapped[int]
    # Only for speech, which is paid by time and has no tokens.
    audio_seconds: Mapped[Decimal | None] = mapped_column(Numeric(10, 3))
    # Exact decimal, not float. One short embedding can cost less than $0.000001.
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 8))
    # True while a call runs. It stays true if an attempt may have been billed without
    # telling us its cost. Tokens and cost then include the highest values for it.
    is_estimate: Mapped[bool] = mapped_column(default=False, server_default=false())
    latency_ms: Mapped[int]
    # Finds the matching logs. For chat answers it is their execution_id.
    request_id: Mapped[str | None] = mapped_column(String(64))
