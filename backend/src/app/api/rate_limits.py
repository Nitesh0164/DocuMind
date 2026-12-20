"""Which route has which rate limit, and who counts as one client.

Every route of /api/v1 names one rule in its decorator: `dependencies=[Depends(CHAT)]`. Such
a dependency runs before the ones in the parameters of the route. So a request over the limit
is refused before the user is loaded from the database, and before anything is searched,
hashed or sent to a model. A test checks that no route is without a rule.
"""

from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import Settings, get_settings
from app.core.rate_limit import Limit, RateLimiter
from app.core.security import InvalidTokenError, TokenType, decode_token

_bearer = HTTPBearer(auto_error=False)


def get_rate_limiter(request: Request) -> RateLimiter | None:
    """The limiter that the lifespan in app/main.py has built. None: RATE_LIMIT_ENABLED is off."""
    if not get_settings().rate_limit_enabled:
        return None
    limiter: RateLimiter = request.app.state.rate_limiter
    return limiter


RateLimiterDep = Annotated[RateLimiter | None, Depends(get_rate_limiter)]


def limits_of(settings: Settings) -> dict[str, Limit]:
    """The limit of each rule below, by its name."""
    return {
        LOGIN.name: settings.rate_limit_login_ip,
        LOGIN_ACCOUNT: settings.rate_limit_login_account,
        REGISTER.name: settings.rate_limit_register,
        GOOGLE_NONCE.name: settings.rate_limit_google_nonce,
        CHAT.name: settings.rate_limit_chat,
        UPLOAD.name: settings.rate_limit_upload,
        DOCUMENT_DELETE.name: settings.rate_limit_document_delete,
        GENERAL.name: settings.rate_limit_general,
    }


def address_of(request: Request) -> str:
    """Where the connection comes from. Headers such as X-Forwarded-For are not read here:
    any client can write them. Behind a proxy, the server program is told which one
    address to trust (FORWARDED_ALLOW_IPS of Uvicorn, set in docker-compose.prod.yml), and
    it then puts the address that this proxy has seen into `request.client`. Without that
    setting, all users behind one proxy share one address."""
    return f"ip:{request.client.host}" if request.client else "ip:unknown"


@dataclass(frozen=True)
class RateLimited:
    """A dependency: count this request, and stop it if it is over the limit of the rule.

    by "address": one counter for each address, whoever is logged in.
    by "user": one counter for each logged-in user. Without a good token, the address counts.
    must_work: if Redis does not answer, refuse the request (503) instead of letting it pass.
    """

    name: str
    by: Literal["address", "user"]
    must_work: bool

    async def __call__(
        self,
        request: Request,
        limiter: RateLimiterDep,
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    ) -> None:
        if limiter is None:
            return
        client = address_of(request)
        if self.by == "user" and credentials is not None:
            # Only the signature and the dates are checked here, which needs no database.
            # This decides whose counter is used, and nothing else. Whether the request is
            # allowed is still decided by get_current_user, after this.
            try:
                secret = get_settings().jwt_secret
                user_id = decode_token(credentials.credentials, TokenType.ACCESS, secret=secret)
                client = f"user:{user_id}"
            except InvalidTokenError:
                pass
        await limiter.hit(self.name, client, must_work=self.must_work)


# Guessing passwords, and filling the database with accounts. Nobody is logged in yet.
LOGIN = RateLimited("login", by="address", must_work=True)
REGISTER = RateLimited("register", by="address", must_work=True)
# The first step of a login with Google: each one saves an entry in Redis for ten minutes.
# A page asks for one when it opens, so this has a counter of its own. With the counter
# of LOGIN, opening the login page a few times would lock the password login.
GOOGLE_NONCE = RateLimited("google_nonce", by="address", must_work=True)
# These cost money or disk space.
CHAT = RateLimited("chat", by="user", must_work=True)
UPLOAD = RateLimited("upload", by="user", must_work=True)
# It cannot be undone, and each one gives a worker something to do.
DOCUMENT_DELETE = RateLimited("document_delete", by="user", must_work=True)
# Everything else, which is only reading. This still works if Redis is down.
GENERAL = RateLimited("general", by="user", must_work=False)
# A new access token. The same counter and the same limit as GENERAL, but nobody is logged
# in here, so the address counts, and it must work: this route gives out a login. The
# price: if Redis is down for longer than an access token lives, reading stops as well.
REFRESH = RateLimited(GENERAL.name, by="address", must_work=True)

LOGIN_ACCOUNT = "login_account"


async def count_new_account(limiter: RateLimiter | None, request: Request) -> None:
    """Count one new account for this address, on the counter of REGISTER.

    A login with Google makes an account if there is none. That must not be a way around
    the limit of the registration form, so both use one counter and one limit.
    """
    if limiter is not None:
        await limiter.hit(REGISTER.name, address_of(request), must_work=True)


async def count_login_attempt(limiter: RateLimiter | None, email: str) -> None:
    """Count one login attempt for this account, from whatever address it comes.

    LOGIN alone does not stop somebody who guesses the password of one account from many
    addresses. `email` is the one that the login looks up: checked and in lowercase. An
    account that does not exist is counted in the same way, so the answer does not reveal
    which emails have an account.
    """
    if limiter is not None:
        await limiter.hit(LOGIN_ACCOUNT, f"account:{email}", must_work=True)
