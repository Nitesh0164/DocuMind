"""Password hashing and signed tokens."""

import asyncio
import secrets
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from pydantic import SecretStr

# Argon2id with the minimum that OWASP recommends: 19 MiB of memory, 2 rounds. The
# library's default needs 64 MiB per login, too much for a small server.
_hasher = PasswordHasher(time_cost=2, memory_cost=19 * 1024, parallelism=1)

# Checked when the email is unknown, so that login takes about as long as for a real user.
UNKNOWN_USER_HASH = _hasher.hash(secrets.token_hex())

_ALGORITHM = "HS256"


async def hash_password(password: SecretStr) -> str:
    """Return a hash that includes its own random salt and settings.

    Hashing is slow on purpose. In a separate thread it does not block other requests.
    """
    return await asyncio.to_thread(_hasher.hash, password.get_secret_value())


async def verify_password(password: SecretStr, password_hash: str) -> bool:
    try:
        return await asyncio.to_thread(_hasher.verify, password_hash, password.get_secret_value())
    except (VerificationError, InvalidHashError):  # wrong password, or a damaged hash
        return False


class TokenType(StrEnum):
    ACCESS = "access"  # sent with every request, short-lived
    REFRESH = "refresh"  # only good for getting a new access token


class InvalidTokenError(Exception):
    """The token is expired, altered, of the wrong type, or not a token at all."""


def create_token(
    user_id: UUID, token_type: TokenType, *, lifetime: timedelta, secret: SecretStr
) -> str:
    """Create a signed token. Everyone can read its content, so it holds no secrets."""
    now = datetime.now(UTC)
    claims = {"sub": str(user_id), "type": token_type.value, "iat": now, "exp": now + lifetime}
    return jwt.encode(claims, secret.get_secret_value(), algorithm=_ALGORITHM)


def decode_token(token: str, expected_type: TokenType, *, secret: SecretStr) -> UUID:
    """Check the token and return the user's ID, or raise InvalidTokenError."""
    try:
        claims = jwt.decode(
            token,
            secret.get_secret_value(),
            # Fixed here. Trusting the algorithm named in the token would let an attacker
            # choose "none", which means "not signed".
            algorithms=[_ALGORITHM],
            options={"require": ["sub", "type", "iat", "exp"]},
        )
        if claims["type"] != expected_type.value:
            raise InvalidTokenError("wrong type")
        return UUID(claims["sub"])
    except (jwt.InvalidTokenError, ValueError) as exc:
        raise InvalidTokenError(type(exc).__name__) from exc
