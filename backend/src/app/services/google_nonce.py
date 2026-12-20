"""Gives out the nonce of a login with Google, and takes it back exactly once.

A token of Google is a text. Whoever has a copy of it could send it to us a second time, or
could make the browser of somebody else send it. Two random texts stop both:

- the nonce: our server makes it, the page gives it to Google, and Google signs it into
  the token. So a token only counts if our server started that login, and only once.
- the secret: our server makes it too, but it never goes to Google. The page keeps it in
  memory and sends it back together with the token. So a token only counts in the browser
  that started that login. A copy of the token alone is worth nothing.

Redis holds one entry for each open login, for ten minutes: the hash of the nonce is the
key, the hash of the secret is the value. Neither text is ever stored or logged itself.

"Compare the secret, then delete the entry" is one script in Redis. Redis runs a script as
one step, so of many requests with the same token exactly one finds the entry. And the
entry is only deleted if the secret is right: somebody who knows a nonce but not its secret
cannot use the login of the real user up.
"""

import asyncio
import hashlib
import secrets
import string
from dataclasses import dataclass

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.exceptions import AuthenticationError
from app.core.logging import get_logger
from app.services.google_identity import GoogleUnavailableError

logger = get_logger(__name__)

# 32 random bytes each: nobody can guess one, with any number of attempts.
_RANDOM_BYTES = 32
# What secrets.token_urlsafe(32) returns: 43 characters of this alphabet.
_TEXT_LENGTH = 43
_ALPHABET = frozenset(string.ascii_letters + string.digits + "-_")

# KEYS[1] is the entry of the nonce. ARGV[1] is the hash of the secret that came with the
# token. Returns 1: found, the secret is right, and the entry is deleted in the same step.
# 0: there is no entry (never given out, expired, or already used). -1: the secret is
# wrong, and the entry stays as it is.
_CONSUME = """
local stored = redis.call('GET', KEYS[1])
if not stored then
  return 0
end
if stored ~= ARGV[1] then
  return -1
end
redis.call('DEL', KEYS[1])
return 1
"""
_CONSUMED, _MISSING, _WRONG_SECRET = 1, 0, -1

# What Redis can do to us: an error, no connection, no answer in time, a strange value.
_PROBLEMS = (RedisError, OSError, TimeoutError, TypeError, ValueError)


class GoogleNonceError(AuthenticationError):
    """This login was not started here, is too old, was already used, or belongs to another
    browser. The caller is not told which one."""

    code = "google_nonce_invalid"


@dataclass(frozen=True)
class IssuedNonce:
    nonce: str  # goes to Google, and comes back inside the signed token
    secret: str  # stays in the memory of the page, and comes back next to the token
    expires_in: int  # seconds


def _is_ours(text: str) -> bool:
    """Whether a text has the form of what issue() gives out. Anything else is never
    hashed or sent to Redis: it could be very long, or half a character."""
    return len(text) == _TEXT_LENGTH and _ALPHABET.issuperset(text)


def _hash(kind: str, text: str) -> str:
    # A plain SHA-256 is enough here. A password needs a slow hash and an email needs a
    # secret key, because both can be guessed from a list. 32 random bytes cannot.
    # `kind` keeps the two apart: a nonce can never be taken for a secret.
    return hashlib.sha256(f"{kind}:{text}".encode()).hexdigest()


class GoogleNonceStore:
    def __init__(
        self, redis: Redis, *, ttl_seconds: int, timeout: float, prefix: str = "google-nonce"
    ) -> None:
        """`timeout` is how long we wait for Redis, in seconds."""
        self._redis = redis
        self._consume = redis.register_script(_CONSUME)  # sends nothing yet
        self._ttl_seconds = ttl_seconds
        self._timeout = timeout
        self._prefix = prefix

    def _key(self, nonce: str) -> str:
        return f"{self._prefix}:{_hash('nonce', nonce)}"

    async def issue(self) -> IssuedNonce:
        """Make a nonce and its secret, and remember their hashes until they expire.

        Raises GoogleUnavailableError if Redis does not answer: without the entry, the login
        could never be finished.
        """
        nonce = secrets.token_urlsafe(_RANDOM_BYTES)
        secret = secrets.token_urlsafe(_RANDOM_BYTES)
        try:
            async with asyncio.timeout(self._timeout):
                # EX: Redis deletes the entry by itself. NX: never write over another one.
                saved = await self._redis.set(
                    self._key(nonce), _hash("secret", secret), ex=self._ttl_seconds, nx=True
                )
            if not saved:
                raise ValueError("not saved")
        except _PROBLEMS as error:
            raise _unavailable("issue", error) from None
        return IssuedNonce(nonce=nonce, secret=secret, expires_in=self._ttl_seconds)

    async def consume(self, nonce: str, secret: str) -> None:
        """Use the nonce up, if it exists and `secret` is the one that was given out with it.

        Raises GoogleNonceError if not. A wrong secret leaves the nonce as it is.
        Raises GoogleUnavailableError if Redis does not answer: nobody is let in then.
        """
        if not (_is_ours(nonce) and _is_ours(secret)):
            raise _refused("malformed")
        try:
            async with asyncio.timeout(self._timeout):
                result = await self._consume(
                    keys=[self._key(nonce)], args=[_hash("secret", secret)]
                )
            # Exactly one of the three numbers of the script. Anything else is no answer:
            # int(1.5) would be 1, and that would let somebody in.
            if type(result) is not int or result not in (_CONSUMED, _MISSING, _WRONG_SECRET):
                raise ValueError("unknown answer")
        except _PROBLEMS as error:
            raise _unavailable("consume", error) from None
        if result == _MISSING:
            raise _refused("unknown_expired_or_used")
        if result == _WRONG_SECRET:
            raise _refused("wrong_secret")


def _refused(reason: str) -> GoogleNonceError:
    """One answer for every reason. The log gets the reason, never the nonce or the secret."""
    logger.warning("google_nonce_refused", reason=reason)
    return GoogleNonceError("This sign-in with Google has expired. Please try again.")


def _unavailable(step: str, error: BaseException) -> GoogleUnavailableError:
    logger.error("google_nonce_unavailable", step=step, error_type=type(error).__name__)
    return GoogleUnavailableError("Google login is not available right now. Try again.")
