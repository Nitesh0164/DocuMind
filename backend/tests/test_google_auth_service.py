"""Tests for GoogleAuthService. Google, Redis and PostgreSQL are fakes in memory. The check
of the token and the nonce store are the real ones."""

import time

import httpx
import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.config import get_settings
from app.core.rate_limit import RateLimitedError
from app.core.security import TokenType
from app.models import User, UserRole
from app.repositories.user import DuplicateEmailError, DuplicateGoogleAccountError
from app.schemas.auth import TokenPairResponse
from app.services.auth import AuthService, RegistrationClosedError
from app.services.google_auth import GoogleAccountExistsError, GoogleAuthService, GoogleSignIn
from app.services.google_identity import (
    GoogleEmailNotVerifiedError,
    GoogleKeys,
    GoogleTokenError,
    GoogleTokenVerifier,
    GoogleUnavailableError,
)
from app.services.google_nonce import GoogleNonceError, IssuedNonce
from tests.conftest import ReadLogs
from tests.google_fakes import (
    CERTS_URL,
    CLIENT_ID,
    GOOGLE_KEY,
    STRANGER_KEY,
    SUBJECT,
    FakeDatabase,
    FakeGoogle,
    FakeNonceRedis,
    nonce_store_with,
    token_of,
)

EMAIL = "anna.muster@example.com"  # the one in the tokens of the tests, in lowercase


class World:
    def __init__(self) -> None:
        self.google = FakeGoogle()
        self.redis = FakeNonceRedis()
        self.database = FakeDatabase()
        self.auth = AuthService(self.database, self.database, get_settings())
        keys = GoogleKeys(self.google.client(), CERTS_URL, timeout=5)
        sign_in = GoogleSignIn(GoogleTokenVerifier(keys, CLIENT_ID), nonce_store_with(self.redis))
        self.service = GoogleAuthService(self.database, self.database, sign_in, self.auth)
        self.new_accounts = 0  # how often the service asked before it made an account
        self.refuse_new_accounts = False

    async def before_new_account(self) -> None:
        self.new_accounts += 1
        if self.refuse_new_accounts:
            raise RateLimitedError(60)

    async def login(
        self, issued: IssuedNonce, *, secret: str | None = None, **claims: object
    ) -> TokenPairResponse:
        """Send the token that Google would make for the login that `issued` started."""
        return await self.service.login(
            token_of(GOOGLE_KEY, "key-1", nonce=issued.nonce, **claims),
            issued.secret if secret is None else secret,
            before_new_account=self.before_new_account,
        )

    async def log_in(self, **claims: object) -> TokenPairResponse:
        """A whole login, as the page does it: start, click, send."""
        return await self.login(await self.service.start(), secret=None, **claims)

    async def user_of(self, tokens: TokenPairResponse) -> User:
        return await self.auth.get_user_for_token(tokens.access_token, TokenType.ACCESS)

    def with_password(self, email: str = EMAIL, role: UserRole = UserRole.USER) -> User:
        user = User(email=email, password_hash="hash-of-a-password", role=role)  # noqa: S106
        return self.database.save(user)


@pytest.fixture
def world() -> World:
    return World()


# --- a new Google account ---


async def test_unknown_google_account_gets_a_normal_account_without_a_password(
    world: World,
) -> None:
    tokens = await world.log_in()

    [user] = world.database.users
    assert (user.email, user.full_name, user.google_sub) == (EMAIL, "Anna Muster", SUBJECT)
    assert user.password_hash is None
    assert user.role is UserRole.USER
    assert world.database.commits == 1
    assert world.new_accounts == 1  # it counted as a registration
    # The tokens are the same kind as after a password login, and they work.
    assert await world.user_of(tokens) is user
    refreshed = await world.auth.refresh(tokens.refresh_token)
    assert await world.auth.get_user_for_token(refreshed.access_token, TokenType.ACCESS) is user
    assert tokens.expires_in == 15 * 60


@pytest.mark.parametrize(
    "claims",
    [
        {"role": "admin"},
        {"roles": ["admin"]},
        {"is_admin": True},
        {"hd": "example.com", "email": "admin@example.com"},
    ],
)
async def test_nothing_in_a_token_can_make_an_admin(
    world: World, claims: dict[str, object]
) -> None:
    await world.log_in(**claims)

    assert [user.role for user in world.database.users] == [UserRole.USER]


@pytest.mark.parametrize(
    ("name", "saved"),
    [
        ("  Anna   Muster ", "Anna Muster"),
        ("Łukasz Żółć", "Łukasz Żółć"),
        (None, None),
        ("12345", None),  # the registration form would refuse it too
        ("Anna\u202eretsuM", None),  # would turn the text around
        ("x" * 101, None),
    ],
)
async def test_name_from_google_must_pass_the_rules_of_the_registration_form(
    world: World, name: str | None, saved: str | None
) -> None:
    await world.log_in(name=name)

    assert [user.full_name for user in world.database.users] == [saved]


# --- a Google account that we know ---


async def test_known_google_account_logs_in_to_its_account(world: World) -> None:
    first = await world.user_of(await world.log_in())

    again = await world.user_of(await world.log_in())

    assert again is first
    assert len(world.database.users) == 1
    assert (world.database.commits, world.new_accounts) == (1, 1)  # only the first time


async def test_account_is_found_by_the_number_of_google_and_not_by_the_email(
    world: World,
) -> None:
    """People change the email of their Google account. It is still their account here."""
    first = await world.user_of(await world.log_in())

    again = await world.user_of(await world.log_in(email="new.address@example.com"))

    assert again is first
    assert first.email == EMAIL  # and we change nothing on our side
    assert len(world.database.users) == 1


async def test_same_email_under_another_google_account_is_not_the_same_person(
    world: World,
) -> None:
    """Google could give an address to somebody else one day. The number decides."""
    await world.log_in()

    with pytest.raises(GoogleAccountExistsError):
        await world.log_in(sub="999999")

    assert [user.google_sub for user in world.database.users] == [SUBJECT]


async def test_roles_and_data_of_an_existing_google_user_are_kept(world: World) -> None:
    admin = world.database.save(
        User(email="boss@example.com", google_sub=SUBJECT, role=UserRole.ADMIN, full_name="Boss")
    )

    user = await world.user_of(await world.log_in(name="Another Name"))

    assert user is admin
    assert (admin.role, admin.full_name, admin.email) == (
        UserRole.ADMIN,
        "Boss",
        "boss@example.com",
    )
    assert world.database.commits == 0  # nothing was written at all


async def test_account_with_a_password_and_google_can_use_both(world: World) -> None:
    both = world.with_password()
    both.google_sub = SUBJECT

    assert await world.user_of(await world.log_in()) is both
    assert both.password_hash == "hash-of-a-password"  # noqa: S105


async def test_closed_account_cannot_be_opened_with_google(
    world: World, read_logs: ReadLogs
) -> None:
    user = await world.user_of(await world.log_in())
    user.is_active = False

    with pytest.raises(GoogleTokenError) as refused:
        await world.log_in()

    assert (refused.value.status_code, refused.value.code) == (401, "google_token_invalid")
    [line] = [line for line in read_logs() if line["event"] == "google_login_failed"]
    assert (line["reason"], line["user_id"]) == ("inactive", str(user.id))


# --- an email that already has an account is never connected ---


async def test_google_account_is_never_connected_to_an_account_by_its_email(
    world: World, read_logs: ReadLogs
) -> None:
    """The owner of the password account and the owner of the Google account could be two
    people. Connecting them would give the second one all documents of the first."""
    existing = world.with_password(role=UserRole.ADMIN)

    with pytest.raises(GoogleAccountExistsError) as refused:
        await world.log_in()

    assert (refused.value.status_code, refused.value.code) == (409, "account_exists")
    assert refused.value.message == (
        "An account with this email already exists. Log in with your email and password."
    )
    # Nothing was connected, changed or added.
    assert world.database.users == [existing]
    assert (existing.google_sub, existing.password_hash) == (None, "hash-of-a-password")
    assert existing.role is UserRole.ADMIN
    assert (world.database.commits, world.new_accounts) == (0, 0)
    [line] = [line for line in read_logs() if line["event"] == "google_login_failed"]
    assert line["reason"] == "email_has_account"
    assert "user_id" not in line


async def test_refused_connection_cannot_be_tried_again_with_the_same_token(
    world: World,
) -> None:
    world.with_password()
    issued = await world.service.start()
    with pytest.raises(GoogleAccountExistsError):
        await world.login(issued)

    with pytest.raises(GoogleNonceError):
        await world.login(issued)


# --- the order: token, then nonce, then account ---


@pytest.mark.parametrize(
    ("claims", "error"),
    [
        ({"aud": "another-site.apps.googleusercontent.com"}, GoogleTokenError),
        ({"iss": "https://accounts.example.com"}, GoogleTokenError),
        ({"exp": int(time.time()) - 3600}, GoogleTokenError),
        ({"sub": None}, GoogleTokenError),
        ({"email": None}, GoogleTokenError),
        ({"email_verified": False}, GoogleEmailNotVerifiedError),
    ],
)
async def test_token_with_a_wrong_claim_does_not_use_the_nonce_up(
    world: World, claims: dict[str, object], error: type[Exception]
) -> None:
    """Every claim is checked before the nonce is touched."""
    issued = await world.service.start()
    entries = dict(world.redis.entries)
    calls = world.redis.calls

    with pytest.raises(error):
        await world.login(issued, secret=None, **claims)

    assert world.redis.entries == entries
    assert world.redis.calls == calls  # Redis was not even asked
    assert world.database.reads == 0  # and no account was looked for
    # The real token of that login still works afterwards.
    assert (await world.user_of(await world.login(issued))).google_sub == SUBJECT


async def test_token_of_a_stranger_cannot_use_up_the_nonce_of_a_user(world: World) -> None:
    issued = await world.service.start()
    forged = token_of(STRANGER_KEY, "key-1", nonce=issued.nonce)

    with pytest.raises(GoogleTokenError):
        await world.service.login(
            forged, issued.secret, before_new_account=world.before_new_account
        )

    assert world.database.users == []
    await world.login(issued)


async def test_token_cannot_be_sent_twice(world: World) -> None:
    issued = await world.service.start()
    await world.login(issued)

    with pytest.raises(GoogleNonceError):
        await world.login(issued)

    assert len(world.database.users) == 1


async def test_token_without_the_secret_of_its_browser_is_refused_and_stays_usable(
    world: World,
) -> None:
    """A copy of a token is not enough. And trying does not spoil the real login."""
    issued, other = await world.service.start(), await world.service.start()

    for secret in ("", "wrong", "A" * 43, other.secret, issued.nonce):
        with pytest.raises(GoogleNonceError):
            await world.login(issued, secret=secret)

    assert world.database.users == []
    assert world.database.reads == 0
    await world.login(issued)  # the browser that has the secret


async def test_token_for_a_login_that_we_did_not_start_is_refused(world: World) -> None:
    """Google signs any nonce that a page gives to it. Only ours count."""
    issued = await world.service.start()

    with pytest.raises(GoogleNonceError):
        await world.service.login(
            token_of(nonce="B" * 43), issued.secret, before_new_account=world.before_new_account
        )

    assert world.database.users == []


async def test_login_that_took_longer_than_ten_minutes_is_refused(world: World) -> None:
    issued = await world.service.start()
    world.redis.later(601)

    with pytest.raises(GoogleNonceError):
        await world.login(issued)

    assert world.database.users == []
    await world.log_in()  # a new start works


# --- limits and failures ---


async def test_new_account_can_be_refused_and_nothing_is_saved(world: World) -> None:
    """The route counts new accounts for an address here, like the registration form."""
    world.refuse_new_accounts = True

    with pytest.raises(RateLimitedError):
        await world.log_in()

    assert world.database.users == []
    assert world.database.commits == 0


async def test_existing_user_is_not_asked_about_new_accounts(world: World) -> None:
    await world.log_in()
    world.refuse_new_accounts = True

    await world.log_in()  # a login, not a registration

    assert world.new_accounts == 1


@pytest.mark.parametrize("hangs", [False, True])
async def test_without_redis_nobody_is_let_in(world: World, hangs: bool) -> None:
    await world.log_in()
    issued = await world.service.start()
    reads = world.database.reads
    world.redis.hangs = hangs
    world.redis.problem = None if hangs else RedisConnectionError("Connection refused")
    world.service._nonces._timeout = 0.05  # type: ignore[attr-defined]  # noqa: SLF001

    with pytest.raises(GoogleUnavailableError):
        await world.login(issued)
    with pytest.raises(GoogleUnavailableError):
        await world.service.start()

    assert world.database.reads == reads  # not even for a user that we know


async def test_without_the_keys_of_google_nobody_is_let_in_and_the_nonce_is_kept(
    world: World,
) -> None:
    issued = await world.service.start()
    world.google.problem = httpx.ConnectError("no route")

    with pytest.raises(GoogleUnavailableError):
        await world.login(issued)

    assert len(world.redis.entries) == 1
    assert world.database.users == []


# --- two requests at the same moment ---


@pytest.mark.parametrize("error", [DuplicateGoogleAccountError(), DuplicateEmailError()])
async def test_two_first_logins_at_the_same_moment_make_one_account(
    world: World, error: Exception
) -> None:
    """The same Google account in two tabs. Both find no account, both try to save one.
    The database refuses the second: for the email or for the Google account, whichever
    rule it checks first. That request must then log in to the account of the first."""
    winner = User(email=EMAIL, google_sub=SUBJECT, role=UserRole.USER)
    world.database.faster = (winner, error)

    tokens = await world.log_in()

    assert world.database.users == [winner]
    assert await world.user_of(tokens) is winner
    assert (world.database.rollbacks, world.database.commits) == (1, 0)


async def test_first_login_in_another_tab_that_ends_between_our_two_checks(
    world: World,
) -> None:
    """We look for the Google account: nothing. The other tab saves its account. We look
    for the email: taken, and by exactly this Google account. That is no stranger. Found
    by CI on Linux, where one of eight logins at the same moment was refused with 409."""
    winner = User(email=EMAIL, google_sub=SUBJECT, role=UserRole.USER)
    world.database.arrives_between_checks = winner

    tokens = await world.log_in()

    assert world.database.users == [winner]
    assert await world.user_of(tokens) is winner
    assert world.new_accounts == 0  # no account was made, so none is counted
    assert (world.database.rollbacks, world.database.commits) == (0, 0)


@pytest.mark.parametrize("google_sub", [None, "the-number-of-another-google-account"])
async def test_other_account_that_arrives_between_our_two_checks_is_not_connected(
    world: World, google_sub: str | None
) -> None:
    """The same email, but a password account or another Google account. The email alone
    never opens an account."""
    winner = User(email=EMAIL, google_sub=google_sub, role=UserRole.USER)
    world.database.arrives_between_checks = winner

    with pytest.raises(GoogleAccountExistsError):
        await world.log_in()

    assert world.database.users == [winner]
    assert winner.google_sub == google_sub
    assert world.new_accounts == 0


async def test_closed_account_that_arrives_between_our_two_checks_stays_closed(
    world: World,
) -> None:
    winner = User(email=EMAIL, google_sub=SUBJECT, role=UserRole.USER, is_active=False)
    world.database.arrives_between_checks = winner

    with pytest.raises(GoogleTokenError):
        await world.log_in()


async def test_registration_with_a_password_at_the_same_moment_is_not_connected(
    world: World,
) -> None:
    """Somebody registers the same email with a password between our check and our INSERT."""
    winner = User(email=EMAIL, password_hash="hash-of-a-password", role=UserRole.USER)  # noqa: S106
    world.database.faster = (winner, DuplicateEmailError())

    with pytest.raises(GoogleAccountExistsError):
        await world.log_in()

    assert world.database.users == [winner]
    assert winner.google_sub is None
    assert (world.database.rollbacks, world.database.commits) == (1, 0)


# --- nothing private in the logs ---


async def test_logs_name_the_user_by_id_and_hold_nothing_private(
    world: World, read_logs: ReadLogs
) -> None:
    issued = await world.service.start()
    token = token_of(nonce=issued.nonce)
    tokens = await world.service.login(
        token, issued.secret, before_new_account=world.before_new_account
    )
    with pytest.raises(GoogleNonceError):
        await world.login(issued)
    world.with_password("other@example.com")
    with pytest.raises(GoogleAccountExistsError):
        await world.log_in(sub="42424242", email="other@example.com")

    lines = read_logs()

    user_id = str(world.database.users[0].id)
    events = [(line["event"], line.get("user_id")) for line in lines]
    assert ("google_user_registered", user_id) in events
    assert ("google_login_succeeded", user_id) in events
    written = str(lines)
    for private in (
        token,
        token.split(".")[1],
        issued.nonce,
        issued.secret,
        tokens.access_token,
        tokens.refresh_token,
        SUBJECT,
        "42424242",
        "@example.com",
        "Anna",
    ):
        assert private not in written


# --- a server that accepts no new accounts ---


def closed(world: World) -> World:
    """The same world, but the service knows that registration is closed."""
    world.service = GoogleAuthService(
        world.database,
        world.database,
        GoogleSignIn(world.service._verifier, world.service._nonces),
        world.auth,
        registration_enabled=False,
    )
    return world


async def test_closed_server_makes_no_account_for_a_new_google_account(
    world: World, read_logs: ReadLogs
) -> None:
    with pytest.raises(RegistrationClosedError) as error:
        await closed(world).log_in()

    assert (error.value.status_code, error.value.code) == (403, "registration_closed")
    assert world.database.users == []
    assert (world.database.commits, world.new_accounts) == (0, 0)  # not counted either
    assert read_logs()[-1]["reason"] == "registration_closed"


async def test_closed_server_gives_one_answer_whether_the_email_has_an_account_or_not(
    world: World,
) -> None:
    """Otherwise the answer would say which emails are registered here."""
    world.with_password()

    with pytest.raises(RegistrationClosedError):
        await closed(world).log_in()

    assert [user.google_sub for user in world.database.users] == [None]  # nothing connected


async def test_closed_server_still_logs_in_a_google_account_that_is_known(world: World) -> None:
    await world.log_in()  # made while the server was open
    [user] = world.database.users

    tokens = await closed(world).log_in()

    assert await world.user_of(tokens) is user
    assert len(world.database.users) == 1
