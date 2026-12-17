"""The shape of a user as the API shows it."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.models import UserRole


class UserResponse(BaseModel):
    """Lists its fields one by one, so the password hash can never slip in."""

    model_config = ConfigDict(from_attributes=True)  # may be filled from a User model

    id: UUID
    email: str
    full_name: str | None  # None for accounts from before we asked for it
    role: UserRole
    created_at: datetime
