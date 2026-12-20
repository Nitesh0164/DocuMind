"""A Google that exists only in the tests: its keys, its tokens and its key server.

No test talks to the real Google. The keys are made here, and so are the tokens that they
sign. To the code under test they look exactly like the real ones.
"""

import asyncio
import base64
import hashlib
import hmac
import json
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID, uuid4

import httpx
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm
from redis.asyncio import Redis

from app.models import User
from app.repositories.user import DuplicateEmailError, DuplicateGoogleAccountError
from app.services.google_nonce import GoogleNonceStore

CLIENT_ID = "1234-tests.apps.googleusercontent.com"
CERTS_URL = "https://keys.google.test/certs"
SUBJECT = "110169484474386276334"
NONCE = "nonce-of-this-login"

# Made once: a new RSA key takes a moment.
GOOGLE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
NEXT_GOOGLE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
STRANGER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
# Too short on purpose: such a key must be refused.
WEAK_KEY = rsa.generate_private_key(public_exponent=65537, key_size=1024)  # noqa: S505


def published(key: rsa.RSAPrivateKey, key_id: str, **changes: object) -> dict[str, Any]:
    """The public half of a key, in the form in which Google publishes it."""
    entry: dict[str, Any] = RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    return entry | {"kid": key_id, "use": "sig", "alg": "RS256"} | changes


def claims_of(**changes: object) -> dict[str, Any]:
    """What Google writes into the token of a normal account. None removes a claim."""
    now = int(time.time())
    claims: dict[str, Any] = {
        "iss": "https://accounts.google.com",
        "azp": CLIENT_ID,
        "aud": CLIENT_ID,
        "sub": SUBJECT,
        "email": "Anna.Muster@Example.com",
        "email_verified": True,
        "nonce": NONCE,
        "name": "Anna Muster",
        "iat": now,
        "exp": now + 3600,
    } | changes
    return {name: value for name, value in claims.items() if value is not None}


def token_of(
    key: rsa.RSAPrivateKey = GOOGLE_KEY, key_id: str | None = "key-1", **changes: object
) -> str:
    """A token as Google signs it."""
    headers = {"kid": key_id} if key_id is not None else None
    return jwt.encode(claims_of(**changes), key, algorithm="RS256", headers=headers)


def _part(content: dict[str, Any]) -> bytes:
    return base64.urlsafe_b64encode(json.dumps(content).encode()).rstrip(b"=")


def unsigned_token(**changes: object) -> str:
    """Says "I am not signed". Whoever believes the token accepts it."""
    return (
        _part({"alg": "none", "kid": "key-1"}) + b"." + _part(claims_of(**changes)) + b"."
    ).decode()


def token_signed_with_the_public_key(**changes: object) -> str:
    """The old trick: the token says "HS256", and is signed with a text that everybody
    knows, the public key. A server that takes the algorithm from the token would check it
    with exactly that text, and find it correct."""
    public_text = GOOGLE_KEY.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    signed = (
        _part({"alg": "HS256", "kid": "key-1", "typ": "JWT"}) + b"." + _part(claims_of(**changes))
    )
    signature = hmac.new(public_text, signed, hashlib.sha256).digest()
    return (signed + b"." + base64.urlsafe_b64encode(signature).rstrip(b"=")).decode()


class Clock:
    """A clock that only moves when a test says so."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class FakeGoogle:
    """The server on which Google publishes its keys."""

    def __init__(self) -> None:
        self.keys: list[dict[str, Any]] = [published(GOOGLE_KEY, "key-1")]
        self.cache_control: str | None = "public, max-age=3600, must-revalidate"
        # What it answers instead: an error of the connection, or another answer.
        self.problem: Exception | httpx.Response | None = None
        self.requests: list[httpx.Request] = []

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self._answer))

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if isinstance(self.problem, Exception):
            raise self.problem
        if self.problem is not None:
            return self.problem
        headers = {"Cache-Control": self.cache_control} if self.cache_control else {}
        return httpx.Response(200, json={"keys": self.keys}, headers=headers)


class FakeNonceRedis:
    """A Redis that keeps entries like the real one does for the nonce store: SET with an
    end, and the script that compares and deletes in one step. A test moves its clock."""

    def __init__(self) -> None:
        self.entries: dict[str, tuple[str, float]] = {}  # key -> (value, end in seconds)
        self.now = 0.0
        self.calls = 0
        self.problem: Exception | None = None  # raised in place of an answer
        self.hangs = False  # never answers
        self.reply: object = None  # sent in place of the real answer, if not None

    async def _start(self) -> None:
        self.calls += 1
        if self.hangs:
            await asyncio.Event().wait()
        if self.problem is not None:
            raise self.problem
        # Redis has deleted what is over.
        self.entries = {key: e for key, e in self.entries.items() if e[1] > self.now}

    async def set(self, key: str, value: str, *, ex: int, nx: bool) -> object:
        await self._start()
        if self.reply is not None:
            return self.reply
        if nx and key in self.entries:
            return None
        self.entries[key] = (value, self.now + ex)
        return True

    def register_script(self, script: str) -> Callable[..., Awaitable[Any]]:
        assert "DEL" in script
        return self._consume

    async def _consume(self, keys: list[str], args: list[str]) -> object:
        await self._start()
        if self.reply is not None:
            return self.reply
        [key], [secret_hash] = keys, args
        if key not in self.entries:
            return 0
        if self.entries[key][0] != secret_hash:
            return -1
        del self.entries[key]
        return 1

    def later(self, seconds: float) -> None:
        self.now += seconds


def nonce_store_with(
    redis: FakeNonceRedis, *, ttl_seconds: int = 600, timeout: float = 0.5
) -> GoogleNonceStore:
    return GoogleNonceStore(cast(Redis, redis), ttl_seconds=ttl_seconds, timeout=timeout)


class FakeDatabase:
    """Plays the roles that both auth services need: the user store and the transaction."""

    def __init__(self) -> None:
        self.users: list[User] = []
        self.commits = 0
        self.rollbacks = 0
        self.reads = 0
        # Another request that saves its row between our check and our INSERT: the row,
        # and the error with which the database then refuses ours.
        self.faster: tuple[User | None, Exception] | None = None
        # Another request that saves its row between our two checks: after we looked for
        # the Google account, and before we look for the email.
        self.arrives_between_checks: User | None = None

    async def get_by_id(self, user_id: UUID) -> User | None:
        self.reads += 1
        return next((user for user in self.users if user.id == user_id), None)

    async def get_by_email(self, email: str) -> User | None:
        self.reads += 1
        return next((user for user in self.users if user.email == email), None)

    async def get_by_google_sub(self, google_sub: str) -> User | None:
        self.reads += 1
        found = next((user for user in self.users if user.google_sub == google_sub), None)
        if self.arrives_between_checks is not None:
            arrived, self.arrives_between_checks = self.arrives_between_checks, None
            self.save(arrived)
        return found

    def save(self, user: User) -> User:
        """What the real database layer fills in."""
        user.id = uuid4()
        user.created_at = datetime.now(UTC)
        if user.is_active is None:
            user.is_active = True
        self.users.append(user)
        return user

    async def add(self, user: User) -> None:
        if self.faster is not None:
            (winner, error), self.faster = self.faster, None
            if winner is not None:
                self.save(winner)
            raise error
        if any(other.email == user.email for other in self.users):
            raise DuplicateEmailError
        # Like the database: many accounts may have no Google account at all.
        if user.google_sub is not None and any(
            other.google_sub == user.google_sub for other in self.users
        ):
            raise DuplicateGoogleAccountError
        self.save(user)

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1
