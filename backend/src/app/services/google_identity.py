"""Checks a token of Google and says which Google account it is about.

After a click on "Continue with Google", Google gives the browser an ID token: a text that
Google has signed. The browser sends it to us. Everybody can send any text, so nothing in
it counts until all of this is true:

1. signature: made with one of Google's own keys, so Google wrote it and nobody changed it
2. audience: made for our client ID, and not for another web site
3. issuer: it says that it comes from Google
4. dates: not expired, and not from the future
5. subject: it names the account by the number that Google never changes ("sub")
6. email: Google has checked that the account owns this address

This module does not know our users and our database. It returns who Google says it is, and
the nonce of the token, which the caller must still check: see GoogleIdentity.nonce.
"""

import asyncio
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from http import HTTPStatus
from typing import Any, Protocol

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from jwt.algorithms import RSAAlgorithm
from pydantic import TypeAdapter, ValidationError

from app.core.exceptions import AppError, AuthenticationError
from app.core.logging import get_logger
from app.schemas.auth import Email

logger = get_logger(__name__)

# The only way that Google signs these tokens. It is fixed here: the token itself also
# names a way, and whoever believes that lets the sender choose "none" or a weaker one.
ALGORITHM = "RS256"
# Google uses both spellings.
ISSUERS = ("accounts.google.com", "https://accounts.google.com")
# The clocks of two computers are never exactly the same. A token lives for one hour, so
# half a minute more changes little. Without it, a token that Google made "one second in
# the future" would be refused.
CLOCK_LEEWAY_SECONDS = 30
# A real token has about 1,200 characters. Nothing longer is even looked at.
MAX_TOKEN_CHARACTERS = 4096
# What Google promises for "sub": at most 255 characters of plain ASCII.
MAX_SUBJECT_CHARACTERS = 255
MAX_NONCE_CHARACTERS = 255
MAX_NAME_CHARACTERS = 300

# Google says with "Cache-Control: max-age=..." how long its keys may be remembered. These
# two keep that inside sensible limits, whatever the header says.
SHORTEST_KEY_LIFETIME_SECONDS = 300
LONGEST_KEY_LIFETIME_SECONDS = 86_400
KEY_LIFETIME_WITHOUT_HEADER_SECONDS = 3600
# A token can name a key that we do not have: Google has new keys, or somebody invented
# the name. We ask Google again, but not more often than this, so that a flood of invented
# names cannot make us flood Google.
SECONDS_BETWEEN_KEY_REQUESTS = 60
# After a failed request we do not try again at once. Otherwise every login would wait for
# its own timeout while Google is away.
SECONDS_AFTER_FAILED_KEY_REQUEST = 10
MAX_KEYS_BYTES = 100_000
SHORTEST_KEY_BITS = 2048

_MAX_AGE = re.compile(r"max-age=(\d+)")
_EMAIL = TypeAdapter(Email)


class GoogleTokenError(AuthenticationError):
    """The token is not a good token of Google for us. The user is told no more than that."""

    code = "google_token_invalid"


class GoogleEmailNotVerifiedError(AppError):
    """The token is good, but Google has not checked that the account owns its email."""

    status_code = HTTPStatus.FORBIDDEN
    code = "google_email_not_verified"


class GoogleUnavailableError(AppError):
    """We could not get the keys of Google, so no token can be checked right now."""

    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    code = "google_unavailable"


@dataclass(frozen=True)
class GoogleIdentity:
    """What a checked token says."""

    # The number of the Google account. It never changes and no other account ever gets
    # it. Our accounts are found by this, never by the email.
    subject: str
    # In lowercase. Google has checked it. It can change later, and Google could give an
    # address to another person one day, so it is no key for finding an account.
    email: str
    # As the person wrote it at Google, not cleaned. None if there is none.
    name: str | None
    # The random text that our server gave to the page before the click. The token proves
    # that Google signed exactly this text. The caller must check that we really gave it
    # out, and use it up: that is what makes a token work only once.
    nonce: str


def create_google_client(timeout: float) -> httpx.AsyncClient:
    """The caller must close it when the app stops.

    A redirect is never followed: the keys come from the address in the settings, which
    can only be one of Google, or not at all.
    """
    return httpx.AsyncClient(timeout=timeout, follow_redirects=False)


class KeySource(Protocol):
    """Where the verifier gets a key. GoogleKeys fits, and so does a fake in tests."""

    async def get(self, key_id: str) -> RSAPublicKey | None: ...


def _read_keys(body: object) -> dict[str, RSAPublicKey]:
    """Take the usable keys out of Google's answer. Raises ValueError if there is none."""
    entries = body.get("keys") if isinstance(body, dict) else None
    if not isinstance(entries, list):
        raise ValueError("no list of keys")
    keys: dict[str, RSAPublicKey] = {}
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(key_id := entry.get("kid"), str):
            continue
        # Only keys that are meant for checking signatures of this kind.
        if entry.get("kty") != "RSA" or entry.get("use", "sig") != "sig":
            continue
        if entry.get("alg", ALGORITHM) != ALGORITHM:
            continue
        try:
            key = RSAAlgorithm.from_jwk(entry)
        except (jwt.InvalidKeyError, ValueError, TypeError):
            # One entry that cannot be read is left out. The library raises all three: a
            # part is missing, is not base64, or is a number where a text belongs.
            continue
        # A private key has no place in a public list, and a short key is easy to break.
        if isinstance(key, RSAPublicKey) and key.key_size >= SHORTEST_KEY_BITS:
            keys[key_id] = key
    if not keys:
        raise ValueError("no usable key")
    return keys


def _lifetime_of(response: httpx.Response) -> float:
    found = _MAX_AGE.search(response.headers.get("Cache-Control", ""))
    seconds = int(found.group(1)) if found else KEY_LIFETIME_WITHOUT_HEADER_SECONDS
    return float(min(max(seconds, SHORTEST_KEY_LIFETIME_SECONDS), LONGEST_KEY_LIFETIME_SECONDS))


class GoogleKeys:
    """The public keys of Google: fetched rarely, and remembered in this process.

    Google changes its keys every few days. So the keys are not written into our code. They
    are read from Google over HTTPS, and read again when they are old or when a token names
    a key that we do not know.
    """

    def __init__(
        self,
        client: httpx.AsyncClient,
        url: str,
        *,
        timeout: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client = client
        self._url = url
        self._timeout = timeout
        self._clock = clock
        self._keys: dict[str, RSAPublicKey] = {}
        self._fresh_until = float("-inf")
        self._asked_at = float("-inf")
        self._failed_at = float("-inf")
        # Many logins at the same moment wait for one request, and do not each send one.
        self._lock = asyncio.Lock()

    async def get(self, key_id: str) -> RSAPublicKey | None:
        """The key with this name, or None if Google has no such key.

        Raises GoogleUnavailableError if the keys are old or missing and cannot be read.
        Old keys are not used in that case: Google may have taken one back for a reason.
        """
        if self._is_fresh() and key_id in self._keys:
            return self._keys[key_id]
        async with self._lock:
            # Somebody else may have fetched the keys while we waited for the lock.
            if self._is_fresh() and (
                key_id in self._keys
                or self._clock() - self._asked_at < SECONDS_BETWEEN_KEY_REQUESTS
            ):
                return self._keys.get(key_id)
            await self._fetch()
        return self._keys.get(key_id)

    def _is_fresh(self) -> bool:
        return self._clock() < self._fresh_until

    async def _fetch(self) -> None:
        now = self._clock()
        if now - self._failed_at < SECONDS_AFTER_FAILED_KEY_REQUEST:
            raise GoogleUnavailableError("Google login is not available right now. Try again.")
        try:
            response = await self._client.get(self._url, timeout=self._timeout)
            response.raise_for_status()
            if len(response.content) > MAX_KEYS_BYTES:
                raise ValueError("too large")
            keys = _read_keys(response.json())
        except (httpx.HTTPError, ValueError) as error:
            self._failed_at = self._clock()
            logger.error("google_keys_not_loaded", error_type=type(error).__name__)
            raise GoogleUnavailableError(
                "Google login is not available right now. Try again."
            ) from None
        self._keys = keys
        self._asked_at = self._clock()
        self._fresh_until = self._asked_at + _lifetime_of(response)
        logger.info("google_keys_loaded", keys=len(keys))


class GoogleTokenVerifier:
    def __init__(self, keys: KeySource, client_id: str) -> None:
        self._keys = keys
        self._client_id = client_id

    async def verify(self, token: str) -> GoogleIdentity:
        """Check everything in the list at the top, or raise.

        Raises GoogleTokenError, GoogleEmailNotVerifiedError or GoogleUnavailableError.
        """
        # A real token is plain ASCII. JSON can carry half of a character ("\ud800"),
        # which the library cannot even read: that would be a crash, and not a refusal.
        if not token or len(token) > MAX_TOKEN_CHARACTERS or not token.isascii():
            raise _refused("size")
        try:
            header = jwt.get_unverified_header(token)
        except jwt.InvalidTokenError:
            raise _refused("not_a_token") from None
        # Before a key is looked for: a token that asks for another way of signing is
        # never checked "its way".
        key_id = header.get("kid")
        if header.get("alg") != ALGORITHM or not isinstance(key_id, str) or not key_id:
            raise _refused("algorithm")
        key = await self._keys.get(key_id)
        if key is None:
            raise _refused("unknown_key")
        try:
            claims = jwt.decode(
                token,
                key,
                algorithms=[ALGORITHM],
                audience=self._client_id,
                issuer=ISSUERS,
                leeway=CLOCK_LEEWAY_SECONDS,
                options={"require": ["iss", "aud", "exp", "iat", "sub"]},
            )
        except jwt.InvalidTokenError as error:
            # The name of the error says what was wrong: the signature, the dates, ...
            raise _refused(type(error).__name__) from None
        # A token may name several web sites. Google makes ours for us alone.
        if claims["aud"] != self._client_id:
            raise _refused("several_audiences")
        return _identity_in(claims)


def _identity_in(claims: dict[str, Any]) -> GoogleIdentity:
    subject = claims["sub"]
    if (
        not isinstance(subject, str)
        or not subject
        or len(subject) > MAX_SUBJECT_CHARACTERS
        or not subject.isascii()
    ):
        raise _refused("subject")
    nonce = claims.get("nonce")
    if not isinstance(nonce, str) or not nonce or len(nonce) > MAX_NONCE_CHARACTERS:
        raise _refused("nonce")
    try:
        email = _EMAIL.validate_python(claims.get("email"))
    except ValidationError:
        raise _refused("email") from None
    # Exactly true. The text "true" is what another, older service of Google sends, and it
    # is not expected in a token.
    if claims.get("email_verified") is not True:
        logger.warning("google_token_refused", reason="email_not_verified")
        raise GoogleEmailNotVerifiedError(
            "Google has not verified the email address of this account."
        )
    name = claims.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > MAX_NAME_CHARACTERS:
        name = None
    return GoogleIdentity(subject=subject, email=email, name=name, nonce=nonce)


def _refused(reason: str) -> GoogleTokenError:
    """One answer for every reason. The reason is for our log, and holds nothing private."""
    logger.warning("google_token_refused", reason=reason)
    return GoogleTokenError("The sign-in with Google did not work. Try again.")
