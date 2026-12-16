"""Writes usage rows. It never commits: that is the service's decision."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import UsageLog


class UsageRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, usage: UsageLog) -> None:
        self._session.add(usage)
        await self._session.flush()
