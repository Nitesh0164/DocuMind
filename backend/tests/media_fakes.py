"""Fakes for the tests of image and video descriptions without a database."""

import base64
from decimal import Decimal
from uuid import UUID

import httpx2

from app.services.cost_guard import TooExpensiveError
from app.services.media_texts import MediaTexts, TextKey
from tests.llm_fakes import answer
from tests.test_llm_service import FakeGuard


def b64(data: bytes) -> bytes:
    """Images and sounds travel as Base64 between our programs, so the models expect it."""
    return base64.b64encode(data)


def described(text: str, finish_reason: str = "stop") -> httpx2.Response:
    """What the model answers if it is asked to describe a picture."""
    message = {"role": "assistant", "content": text}
    return answer(choices=[{"index": 0, "finish_reason": finish_reason, "message": message}])


class BudgetGuard(FakeGuard):
    """Also remembers each check of the daily budget. The real one asks PostgreSQL."""

    def __init__(self) -> None:
        super().__init__()
        self.checked: list[Decimal] = []
        self.too_expensive = False

    async def check_total(self, user_id: UUID, cost: Decimal) -> None:
        self.steps.append("check")
        self.checked.append(cost)
        if self.too_expensive:
            raise TooExpensiveError(possible_tomorrow=True)


class FakeTexts(MediaTexts):
    """Keeps the bought texts in memory. `steps` is shared, to see what happened first."""

    def __init__(self, steps: list[str]) -> None:
        self._steps = steps
        self.saved: dict[tuple[UUID, TextKey], str] = {}
        self.owners: dict[UUID, UUID] = {}  # the owner of each document, as far as known

    async def find(self, owner_id: UUID, document_id: UUID, key: TextKey) -> str | None:
        if self.owners.setdefault(document_id, owner_id) != owner_id:
            return None  # like the real one: only the owner finds a text
        return self.saved.get((document_id, key))

    async def save(self, document_id: UUID, key: TextKey, content: str) -> None:
        self._steps.append("save")
        self.saved[(document_id, key)] = content
