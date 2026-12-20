"""Reads and writes the list of documents whose vectors and files have to be removed.

It never commits: that is the service's decision.
"""

from collections.abc import Sequence
from datetime import timedelta
from uuid import UUID

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import DeletionStatus, DocumentDeletion

# The time right now. now() would be the start of the transaction.
_NOW = func.clock_timestamp()


class DocumentDeletionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, owner_id: UUID, document_id: UUID, storage_key: str) -> None:
        """Only call this in the transaction that deletes the document itself."""
        self._session.add(
            DocumentDeletion(owner_id=owner_id, document_id=document_id, storage_key=storage_key)
        )
        await self._session.flush()

    async def announce(
        self, owner_id: UUID, document_id: UUID, storage_key: str, grace: timedelta
    ) -> None:
        """For an upload, before it saves its file: if nobody takes this row back within
        `grace`, a worker removes the file. Commit before the file is saved."""
        await self._session.execute(
            insert(DocumentDeletion).values(
                owner_id=owner_id,
                document_id=document_id,
                storage_key=storage_key,
                next_attempt_at=_NOW + grace,
            )
        )

    async def take_back(self, document_id: UUID) -> bool:
        """For an upload, in the transaction that saves its document. False: too late, a
        worker may have removed the file already. Then the document must not be saved.

        The worker starts on a row with one UPDATE that counts the attempt, and only when
        the row is due. This DELETE wants the opposite, so of the two only one can win:
        the second one waits for the first, and then finds that the row no longer fits.
        """
        taken = await self._session.scalar(
            delete(DocumentDeletion)
            .where(
                DocumentDeletion.document_id == document_id,
                DocumentDeletion.status == DeletionStatus.PENDING,
                DocumentDeletion.attempts == 0,
                DocumentDeletion.next_attempt_at > _NOW,
            )
            .returning(DocumentDeletion.id)
        )
        return taken is not None

    async def get(self, document_id: UUID) -> DocumentDeletion | None:
        return await self._session.scalar(
            select(DocumentDeletion).where(DocumentDeletion.document_id == document_id)
        )

    async def list_due(self, limit: int) -> Sequence[UUID]:
        """The documents whose clean-up should run now, the one that waits longest first."""
        rows = await self._session.scalars(
            select(DocumentDeletion.document_id)
            .where(
                DocumentDeletion.status != DeletionStatus.FAILED,
                DocumentDeletion.next_attempt_at <= _NOW,
            )
            .order_by(DocumentDeletion.next_attempt_at)
            .limit(limit)
        )
        return rows.all()

    async def take(
        self, document_id: UUID, lease: timedelta, max_attempts: int
    ) -> DocumentDeletion | None:
        """Start an attempt, if one is due. None: nothing to do, or somebody else has it.

        Checking and taking are one statement, so of two workers only one gets the row. The
        attempt is counted here, before any work: a worker that crashes is counted as well.
        If it crashes, the row is due again after `lease`.
        """
        return await self._session.scalar(
            update(DocumentDeletion)
            .where(
                DocumentDeletion.document_id == document_id,
                DocumentDeletion.status != DeletionStatus.FAILED,
                DocumentDeletion.attempts < max_attempts,
                DocumentDeletion.next_attempt_at <= _NOW,
            )
            .values(attempts=DocumentDeletion.attempts + 1, next_attempt_at=_NOW + lease)
            .returning(DocumentDeletion)
            # The values of the database, also if this session has seen the row before.
            .execution_options(populate_existing=True)
        )

    async def give_up_exhausted(self, max_attempts: int) -> Sequence[DocumentDeletion]:
        """Mark what has used all its attempts and is due again: its last worker crashed."""
        rows = await self._session.scalars(
            update(DocumentDeletion)
            .where(
                DocumentDeletion.status != DeletionStatus.FAILED,
                DocumentDeletion.attempts >= max_attempts,
                DocumentDeletion.next_attempt_at <= _NOW,
            )
            .values(status=DeletionStatus.FAILED, last_error="worker_crashed")
            .returning(DocumentDeletion)
            .execution_options(populate_existing=True)
        )
        return rows.all()

    async def confirm_later(self, document_id: UUID, delay: timedelta) -> None:
        """Everything was removed. Look again after `delay`, with all attempts back."""
        await self._session.execute(
            update(DocumentDeletion)
            .where(DocumentDeletion.document_id == document_id)
            .values(
                status=DeletionStatus.CONFIRMING,
                attempts=0,
                checks=0,
                last_error=None,
                next_attempt_at=_NOW + delay,
            )
        )

    async def found_empty(self, document_id: UUID, delay: timedelta) -> None:
        """A later look has found nothing. Count it, and look again after `delay`."""
        await self._session.execute(
            update(DocumentDeletion)
            .where(DocumentDeletion.document_id == document_id)
            .values(
                status=DeletionStatus.VERIFIED,
                attempts=0,
                checks=DocumentDeletion.checks + 1,
                last_error=None,
                next_attempt_at=_NOW + delay,
            )
        )

    async def postpone(
        self,
        document_id: UUID,
        error: str,
        delay: timedelta,
        *,
        give_up: bool,
        found_again: bool = False,
    ) -> None:
        """The attempt did not finish. `give_up`: it was the last one. `found_again`:
        something was there that had been removed before, so the looks start again."""
        values: dict[str, object] = {"last_error": error, "next_attempt_at": _NOW + delay}
        if found_again:
            values |= {"status": DeletionStatus.CONFIRMING, "checks": 0}
        if give_up:
            values["status"] = DeletionStatus.FAILED
        await self._session.execute(
            update(DocumentDeletion)
            .where(DocumentDeletion.document_id == document_id)
            .values(**values)
        )

    async def give_back(self, document_id: UUID) -> None:
        """The attempt was interrupted from outside, so it does not count. Due at once."""
        await self._session.execute(
            update(DocumentDeletion)
            .where(DocumentDeletion.document_id == document_id, DocumentDeletion.attempts > 0)
            .values(attempts=DocumentDeletion.attempts - 1, next_attempt_at=_NOW)
        )
