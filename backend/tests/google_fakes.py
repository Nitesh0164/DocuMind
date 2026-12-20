"""A Google that exists only in the tests: its keys, its tokens and its key server.

No test talks to the real Google. The keys are made here, and so are the tokens that they
sign. To the code under test they look exactly like the real ones.
"""

import base64
import hashlib
import hmac
import json
import time
from typing import Any

import httpx
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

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
