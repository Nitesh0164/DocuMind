"""Tests for the check of Google's tokens. Google itself is a fake: see google_fakes.py."""

import asyncio
import time
from typing import Any

import httpx
import pytest
from jwt.algorithms import RSAAlgorithm

from app.core.exceptions import AuthenticationError
from app.services.google_identity import (
    CLOCK_LEEWAY_SECONDS,
    LONGEST_KEY_LIFETIME_SECONDS,
    MAX_TOKEN_CHARACTERS,
    SECONDS_AFTER_FAILED_KEY_REQUEST,
    SECONDS_BETWEEN_KEY_REQUESTS,
    SHORTEST_KEY_LIFETIME_SECONDS,
    GoogleEmailNotVerifiedError,
    GoogleIdentity,
    GoogleKeys,
    GoogleTokenError,
    GoogleTokenVerifier,
    GoogleUnavailableError,
)
from tests.conftest import ReadLogs
from tests.google_fakes import (
    CERTS_URL,
    CLIENT_ID,
    GOOGLE_KEY,
    NEXT_GOOGLE_KEY,
    NONCE,
    STRANGER_KEY,
    SUBJECT,
    WEAK_KEY,
    Clock,
    FakeGoogle,
    published,
    token_of,
    token_signed_with_the_public_key,
    unsigned_token,
)


class World:
    def __init__(self) -> None:
        self.google = FakeGoogle()
        self.clock = Clock()
        self.keys = GoogleKeys(self.google.client(), CERTS_URL, timeout=5, clock=self.clock)
        self.verifier = GoogleTokenVerifier(self.keys, CLIENT_ID)

    async def verify(self, token: str) -> GoogleIdentity:
        return await self.verifier.verify(token)

    async def refuses(self, token: str) -> GoogleTokenError:
        with pytest.raises(GoogleTokenError) as refused:
            await self.verify(token)
        return refused.value


@pytest.fixture
def world() -> World:
    return World()


def reasons(read_logs: ReadLogs) -> list[str]:
    return [line["reason"] for line in read_logs() if line["event"] == "google_token_refused"]


# --- a good token ---


async def test_good_token_says_who_it_is_about(world: World) -> None:
    identity = await world.verify(token_of())

    assert identity == GoogleIdentity(
        subject=SUBJECT,
        email="anna.muster@example.com",  # in lowercase, as all our emails are
        name="Anna Muster",
        nonce=NONCE,  # given back, so that the caller can check and use it up
    )
    # The keys were read from the address in the settings, and from nowhere else.
    assert [str(request.url) for request in world.google.requests] == [CERTS_URL]


@pytest.mark.parametrize("issuer", ["accounts.google.com", "https://accounts.google.com"])
async def test_both_spellings_of_google_are_accepted(world: World, issuer: str) -> None:
    assert (await world.verify(token_of(iss=issuer))).subject == SUBJECT


@pytest.mark.parametrize("name", [None, "", "   ", 7, "x" * 301])
async def test_name_is_optional_and_a_strange_one_is_left_out(world: World, name: object) -> None:
    identity = await world.verify(token_of(name=name))

    assert identity.name is None
    assert identity.subject == SUBJECT


async def test_clocks_may_differ_by_a_few_seconds_but_not_more(world: World) -> None:
    now = int(time.time())
    almost = CLOCK_LEEWAY_SECONDS - 10

    # Google's clock is a little ahead of ours, or the token expired a moment ago.
    await world.verify(token_of(iat=now + almost))
    await world.verify(token_of(exp=now - almost))

    await world.refuses(token_of(iat=now + CLOCK_LEEWAY_SECONDS + 60))
    await world.refuses(token_of(exp=now - CLOCK_LEEWAY_SECONDS - 60))


# --- tokens that must be refused ---


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        # Made for another web site. The most important check after the signature:
        # without it, a token that a user gave to any other site would log in here.
        ({"aud": "another-site.apps.googleusercontent.com"}, "InvalidAudienceError"),
        ({"aud": [CLIENT_ID, "another-site.apps.googleusercontent.com"]}, "several_audiences"),
        ({"aud": None}, "MissingRequiredClaimError"),
        # Not from Google. The last one only starts like Google.
        ({"iss": "https://accounts.example.com"}, "InvalidIssuerError"),
        ({"iss": "https://accounts.google.com.example.com"}, "InvalidIssuerError"),
        ({"iss": "accounts.google.co"}, "InvalidIssuerError"),
        ({"iss": None}, "MissingRequiredClaimError"),
        # Too old, or without a date at all.
        ({"exp": int(time.time()) - 3600}, "ExpiredSignatureError"),
        ({"exp": None}, "MissingRequiredClaimError"),
        ({"iat": None}, "MissingRequiredClaimError"),
        ({"iat": int(time.time()) + 3600}, "ImmatureSignatureError"),
        # No account, or a name for it that Google would never write.
        ({"sub": None}, "MissingRequiredClaimError"),
        ({"sub": ""}, "subject"),
        ({"sub": "1" * 256}, "subject"),
        ({"sub": "１２３"}, "subject"),  # digits, but not ASCII
        # The login was not started by our page.
        ({"nonce": None}, "nonce"),
        ({"nonce": ""}, "nonce"),
        ({"nonce": 12345}, "nonce"),
        ({"nonce": "n" * 256}, "nonce"),
        ({"email": None}, "email"),
        ({"email": "not an address"}, "email"),
        ({"email": ["a@example.com"]}, "email"),
    ],
)
async def test_token_with_a_wrong_claim_is_refused(
    world: World, read_logs: ReadLogs, changes: dict[str, Any], reason: str
) -> None:
    error = await world.refuses(token_of(**changes))

    assert reasons(read_logs) == [reason]
    # One answer for everything. The reason is only in our log.
    assert (error.status_code, error.code) == (401, "google_token_invalid")
    assert error.message == "The sign-in with Google did not work. Try again."
    assert isinstance(error, AuthenticationError)


async def test_sub_that_is_not_a_text_is_refused(world: World) -> None:
    await world.refuses(token_of(sub=110169484474386276334))


async def test_token_signed_by_somebody_else_is_refused(world: World, read_logs: ReadLogs) -> None:
    """It names Google's key, and everything in it looks right. Only the signature is not
    Google's."""
    await world.refuses(token_of(STRANGER_KEY, "key-1"))

    assert reasons(read_logs) == ["InvalidSignatureError"]


async def test_token_that_was_changed_after_signing_is_refused(world: World) -> None:
    header, _, signature = token_of().split(".")
    _, other_claims, _ = token_of(sub="999", email="admin@example.com").split(".")

    await world.refuses(f"{header}.{other_claims}.{signature}")


async def test_token_cannot_choose_how_it_is_checked(world: World, read_logs: ReadLogs) -> None:
    """Both tokens would pass on a server that takes the algorithm from the token."""
    await world.refuses(unsigned_token())
    await world.refuses(token_signed_with_the_public_key())

    assert reasons(read_logs) == ["algorithm", "algorithm"]
    # They were refused before anything was done for them: no key was fetched.
    assert world.google.requests == []


@pytest.mark.parametrize(
    "token",
    ["", " ", "abc", "a.b.c", "..", "ey.ey.ey", "x" * (MAX_TOKEN_CHARACTERS + 1), "\x00\ud800"],
)
async def test_text_that_is_no_token_is_refused_without_asking_google(
    world: World, token: str
) -> None:
    await world.refuses(token)

    assert world.google.requests == []


async def test_token_without_the_name_of_its_key_is_refused(world: World) -> None:
    await world.refuses(token_of(key_id=None))
    await world.refuses(token_of(key_id=""))

    assert world.google.requests == []


# --- the email must be verified ---


@pytest.mark.parametrize("verified", [False, None, "true", 1, "yes"])
async def test_account_whose_email_google_has_not_checked_is_refused(
    world: World, read_logs: ReadLogs, verified: object
) -> None:
    """Somebody can make a Google account with an address that is not theirs. Until Google
    has checked it, the address in the token proves nothing."""
    with pytest.raises(GoogleEmailNotVerifiedError) as refused:
        await world.verify(token_of(email_verified=verified))

    assert (refused.value.status_code, refused.value.code) == (403, "google_email_not_verified")
    assert reasons(read_logs) == ["email_not_verified"]


# --- nothing private in errors and logs ---


async def test_errors_and_logs_never_hold_the_token_or_who_it_is_about(
    world: World, read_logs: ReadLogs
) -> None:
    bad = token_of(STRANGER_KEY)
    good = token_of()

    error = await world.refuses(bad)
    await world.verify(good)
    with pytest.raises(GoogleEmailNotVerifiedError) as unverified:
        await world.verify(token_of(email_verified=False))

    written = str(read_logs()) + error.message + str(error) + unverified.value.message
    for private in (bad, good, bad.split(".")[1], SUBJECT, "anna.muster", "Anna", NONCE):
        assert private not in written
    assert error.__cause__ is None  # the error of the library could name a claim


# --- the keys of Google ---


async def test_keys_are_fetched_once_and_then_remembered(world: World) -> None:
    for _ in range(5):
        await world.verify(token_of())

    assert len(world.google.requests) == 1


async def test_many_logins_at_the_same_moment_fetch_the_keys_once(world: World) -> None:
    identities = await asyncio.gather(*(world.verify(token_of()) for _ in range(20)))

    assert len(identities) == 20
    assert len(world.google.requests) == 1


async def test_keys_are_fetched_again_when_google_says_they_are_old(world: World) -> None:
    await world.verify(token_of())
    world.clock.now += 3599
    await world.verify(token_of())
    assert len(world.google.requests) == 1

    world.clock.now += 2  # "max-age=3600" is over
    await world.verify(token_of())

    assert len(world.google.requests) == 2


@pytest.mark.parametrize(
    ("header", "lifetime"),
    [
        ("public, max-age=1", SHORTEST_KEY_LIFETIME_SECONDS),  # never asked every second
        ("max-age=999999999", LONGEST_KEY_LIFETIME_SECONDS),  # never kept for years
        ("no-store", 3600),
        (None, 3600),
    ],
)
async def test_how_long_keys_are_kept_has_limits(
    world: World, header: str | None, lifetime: int
) -> None:
    world.google.cache_control = header
    await world.verify(token_of())

    world.clock.now += lifetime - 1
    await world.verify(token_of())
    assert len(world.google.requests) == 1

    world.clock.now += 2
    await world.verify(token_of())
    assert len(world.google.requests) == 2


async def test_new_key_of_google_is_found_without_waiting(world: World) -> None:
    """Google changes its keys every few days. The first token with a new key must work."""
    await world.verify(token_of())
    world.google.keys = [published(GOOGLE_KEY, "key-1"), published(NEXT_GOOGLE_KEY, "key-2")]
    world.clock.now += SECONDS_BETWEEN_KEY_REQUESTS + 1  # long before the keys are old

    identity = await world.verify(token_of(NEXT_GOOGLE_KEY, "key-2"))

    assert identity.subject == SUBJECT
    assert len(world.google.requests) == 2


async def test_key_that_google_took_back_stops_working(world: World) -> None:
    await world.verify(token_of())
    world.google.keys = [published(NEXT_GOOGLE_KEY, "key-2")]
    world.clock.now += 3601

    await world.refuses(token_of())  # signed with the old key

    await world.verify(token_of(NEXT_GOOGLE_KEY, "key-2"))


async def test_invented_key_names_cannot_make_us_flood_google(
    world: World, read_logs: ReadLogs
) -> None:
    await world.verify(token_of())

    for number in range(50):
        await world.refuses(token_of(STRANGER_KEY, f"invented-{number}"))

    # Fetched once at the start. All the invented names together caused no request: the
    # keys had just been read.
    assert len(world.google.requests) == 1
    assert set(reasons(read_logs)) == {"unknown_key"}

    world.clock.now += SECONDS_BETWEEN_KEY_REQUESTS + 1
    for number in range(50):
        await world.refuses(token_of(STRANGER_KEY, f"invented-{number}"))
    assert len(world.google.requests) == 2  # one more per minute, not fifty


async def test_key_with_the_right_name_but_of_a_stranger_does_not_help(world: World) -> None:
    """The name of a key is only a hint where to look. The signature decides."""
    await world.refuses(token_of(STRANGER_KEY, "key-1"))
    assert (await world.verify(token_of())).subject == SUBJECT


@pytest.mark.parametrize(
    "keys",
    [
        [published(GOOGLE_KEY, "key-1", kty="EC")],
        [published(GOOGLE_KEY, "key-1", use="enc")],  # a key for hiding, not for signing
        [published(GOOGLE_KEY, "key-1", alg="RS512")],
        [published(WEAK_KEY, "key-1")],  # too short to be safe
        [published(GOOGLE_KEY, "key-1", n="not a number")],
        [published(GOOGLE_KEY, "key-1", kid=7)],
        ["key-1"],
        [],
    ],
)
async def test_answer_without_a_usable_key_counts_as_no_answer(
    world: World, keys: list[Any]
) -> None:
    world.google.keys = keys

    with pytest.raises(GoogleUnavailableError):
        await world.verify(token_of())


# The test itself signs with the weak key, and the library warns about that.
@pytest.mark.filterwarnings("ignore::jwt.warnings.InsecureKeyLengthWarning")
async def test_usable_keys_are_taken_and_the_others_are_left_out(world: World) -> None:
    world.google.keys = [
        published(WEAK_KEY, "weak"),
        {"kid": "half"},
        published(GOOGLE_KEY, "key-1"),
    ]

    assert (await world.verify(token_of())).subject == SUBJECT
    await world.refuses(token_of(WEAK_KEY, "weak"))


@pytest.mark.parametrize(
    "broken",
    [
        {"n": "not a number"},  # not base64
        {"n": 5},  # a number where a text belongs
        {"n": None},
        {"n": ""},
        {"e": "AA"},  # an exponent of zero
        {"n": "AQ"},  # a key of one byte
        {"e": ["AQAB"]},
    ],
)
async def test_one_broken_key_does_not_spoil_the_others(
    world: World, broken: dict[str, Any]
) -> None:
    """Without this, one bad entry in the list of Google would stop every login."""
    world.google.keys = [published(NEXT_GOOGLE_KEY, "broken", **broken)]
    with pytest.raises(GoogleUnavailableError):  # alone, it is no key at all
        await world.verify(token_of(NEXT_GOOGLE_KEY, "broken"))

    world.clock.now += SECONDS_AFTER_FAILED_KEY_REQUEST + 1
    world.google.keys = [
        published(NEXT_GOOGLE_KEY, "broken", **broken),
        published(GOOGLE_KEY, "key-1"),
    ]

    assert (await world.verify(token_of())).subject == SUBJECT
    await world.refuses(token_of(NEXT_GOOGLE_KEY, "broken"))


async def test_private_key_in_the_list_is_never_used(world: World) -> None:
    leaked: dict[str, Any] = RSAAlgorithm.to_jwk(GOOGLE_KEY, as_dict=True)
    world.google.keys = [leaked | {"kid": "key-1", "use": "sig", "alg": "RS256"}]

    with pytest.raises(GoogleUnavailableError):
        await world.verify(token_of())


@pytest.mark.parametrize(
    "problem",
    [
        httpx.ConnectError("no route"),
        httpx.ReadTimeout("too slow"),
        httpx.Response(500, text="Internal error"),
        httpx.Response(404),
        httpx.Response(302, headers={"Location": "https://evil.example/certs"}),
        httpx.Response(200, text="<html>not json</html>"),
        httpx.Response(200, json=["keys"]),
        httpx.Response(200, json={"keys": "many"}),
        httpx.Response(200, content=b'{"keys": [' + b" " * 100_001 + b"]}"),
    ],
)
async def test_without_the_keys_nobody_is_let_in(
    world: World, read_logs: ReadLogs, problem: Exception | httpx.Response
) -> None:
    """Not "let everybody in", and not "use what we had": a 503, and no login."""
    world.google.problem = problem

    with pytest.raises(GoogleUnavailableError) as failed:
        await world.verify(token_of())

    assert (failed.value.status_code, failed.value.code) == (503, "google_unavailable")
    assert failed.value.__cause__ is None
    assert len(world.google.requests) == 1  # a redirect is not followed
    [line] = [line for line in read_logs() if line["event"] == "google_keys_not_loaded"]
    assert line["level"] == "error"


async def test_old_keys_are_not_used_while_google_is_away(world: World) -> None:
    await world.verify(token_of())
    world.clock.now += 3601
    world.google.problem = httpx.ConnectError("no route")

    with pytest.raises(GoogleUnavailableError):
        await world.verify(token_of())


async def test_failed_request_is_not_repeated_at_once_and_works_again_later(
    world: World,
) -> None:
    world.google.problem = httpx.ConnectError("no route")
    for _ in range(10):
        with pytest.raises(GoogleUnavailableError):
            await world.verify(token_of())
    assert len(world.google.requests) == 1  # ten logins did not wait for ten timeouts

    world.google.problem = None
    world.clock.now += SECONDS_AFTER_FAILED_KEY_REQUEST + 1

    assert (await world.verify(token_of())).subject == SUBJECT
    assert len(world.google.requests) == 2


async def test_request_for_the_keys_has_a_timeout() -> None:
    seen: list[dict[str, Any]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request.extensions["timeout"])
        return httpx.Response(200, json={"keys": [published(GOOGLE_KEY, "key-1")]})

    client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    verifier = GoogleTokenVerifier(GoogleKeys(client, CERTS_URL, timeout=2.5), CLIENT_ID)

    await verifier.verify(token_of())

    assert seen == [{"connect": 2.5, "read": 2.5, "write": 2.5, "pool": 2.5}]


async def test_login_that_is_given_up_is_not_turned_into_an_error_of_google() -> None:
    async def never(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(3600)
        raise AssertionError("not reached")

    client = httpx.AsyncClient(transport=httpx.MockTransport(never))
    keys = GoogleKeys(client, CERTS_URL, timeout=5)
    waiting = asyncio.create_task(GoogleTokenVerifier(keys, CLIENT_ID).verify(token_of()))
    await asyncio.sleep(0.05)

    waiting.cancel()

    with pytest.raises(asyncio.CancelledError):
        await waiting
    # The lock is free again: the next login is not stuck behind the one that left.
    assert not keys._lock.locked()  # noqa: SLF001
