"""Tests for password hashing and tokens."""

import base64
import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import jwt
import pytest
from pydantic import SecretStr

from app.core.security import (
    InvalidTokenError,
    TokenClaims,
    TokenType,
    create_token,
    decode_token,
    hash_password,
    read_token,
    verify_password,
)

SECRET = SecretStr("s" * 48)
USER_ID = uuid4()
PASSWORD = SecretStr("correct horse battery")


def sign(changes: dict[str, Any], *, key: str = "s" * 48, algorithm: str = "HS256") -> str:
    """Build a token by hand. A value of None removes that claim."""
    now = datetime.now(UTC)
    claims = {"sub": str(USER_ID), "type": "access", "iat": now, "exp": now + timedelta(hours=1)}
    claims = {name: value for name, value in (claims | changes).items() if value is not None}
    return jwt.encode(claims, key, algorithm=algorithm)


async def test_password_is_hashed_with_argon2id_and_a_random_salt() -> None:
    first, second = await hash_password(PASSWORD), await hash_password(PASSWORD)

    assert first.startswith("$argon2id$v=19$m=19456,t=2,p=1$")
    assert first != second
    assert PASSWORD.get_secret_value() not in first


async def test_only_the_right_password_is_accepted() -> None:
    password_hash = await hash_password(PASSWORD)

    assert await verify_password(PASSWORD, password_hash)
    assert not await verify_password(SecretStr("Correct horse battery"), password_hash)
    assert not await verify_password(SecretStr(""), password_hash)


@pytest.mark.parametrize("damaged", ["", "not-a-hash", "$argon2id$v=19$m=19456"])
async def test_damaged_hash_refuses_the_login_without_crashing(damaged: str) -> None:
    assert not await verify_password(PASSWORD, damaged)


@pytest.mark.parametrize("token_type", list(TokenType))
def test_token_returns_its_user(token_type: TokenType) -> None:
    token = create_token(USER_ID, token_type, lifetime=timedelta(minutes=1), secret=SECRET)

    assert decode_token(token, token_type, secret=SECRET) == USER_ID


def test_token_holds_nothing_private() -> None:
    token = create_token(USER_ID, TokenType.ACCESS, lifetime=timedelta(minutes=1), secret=SECRET)

    claims = jwt.decode(token, options={"verify_signature": False})
    assert claims.keys() == {"sub", "type", "iat", "exp"}


def test_refresh_token_is_not_an_access_token_and_vice_versa() -> None:
    for real, wanted in [
        (TokenType.REFRESH, TokenType.ACCESS),
        (TokenType.ACCESS, TokenType.REFRESH),
    ]:
        token = create_token(USER_ID, real, lifetime=timedelta(minutes=1), secret=SECRET)
        with pytest.raises(InvalidTokenError):
            decode_token(token, wanted, secret=SECRET)


def test_hand_built_token_is_accepted() -> None:
    """Proves that the refusals below come from the one thing each of them changes."""
    assert decode_token(sign({}), TokenType.ACCESS, secret=SECRET) == USER_ID


def unsigned() -> str:
    """A token that says it needs no signature. The classic attack on JWT."""

    def encode(part: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(part).encode()).rstrip(b"=").decode()

    claims = {"sub": str(USER_ID), "type": "access", "iat": 0, "exp": 9_999_999_999}
    return f"{encode({'alg': 'none', 'typ': 'JWT'})}.{encode(claims)}."


def with_other_content() -> str:
    """A real signature under changed content."""
    header, _, signature = sign({}).split(".")
    _, other_content, _ = sign({"sub": str(uuid4())}).split(".")
    return f"{header}.{other_content}.{signature}"


@pytest.mark.parametrize(
    "token",
    [
        pytest.param(sign({"exp": datetime(2020, 1, 1, tzinfo=UTC)}), id="expired"),
        pytest.param(sign({}, key="another-key-" + "x" * 32), id="signed with another key"),
        pytest.param(sign({}, algorithm="HS384"), id="another algorithm"),
        pytest.param(unsigned(), id="not signed"),
        pytest.param(with_other_content(), id="content changed"),
        pytest.param(sign({"exp": None}), id="never expires"),
        pytest.param(sign({"type": None}), id="no type"),
        pytest.param(sign({"sub": None}), id="no user"),
        pytest.param(sign({"sub": "not-a-uuid"}), id="user is not a UUID"),
        pytest.param("", id="empty"),
        pytest.param("a.b.c", id="nonsense"),
        pytest.param("é" * 20, id="not ASCII"),
    ],
)
def test_bad_token_is_refused(token: str) -> None:
    with pytest.raises(InvalidTokenError):
        decode_token(token, TokenType.ACCESS, secret=SECRET)


# --- the login of a demo account ---


@pytest.mark.parametrize("token_type", list(TokenType))
def test_token_can_name_one_login_of_a_shared_account(token_type: TokenType) -> None:
    visitor = uuid4()
    token = create_token(
        USER_ID, token_type, lifetime=timedelta(minutes=5), secret=SECRET, visitor_id=visitor
    )

    assert read_token(token, token_type, secret=SECRET) == TokenClaims(USER_ID, visitor)
    assert decode_token(token, token_type, secret=SECRET) == USER_ID


def test_normal_token_names_no_login() -> None:
    token = create_token(USER_ID, TokenType.ACCESS, lifetime=timedelta(minutes=5), secret=SECRET)

    assert read_token(token, TokenType.ACCESS, secret=SECRET) == TokenClaims(USER_ID, None)
    assert "vis" not in jwt.decode(token, options={"verify_signature": False})


def test_nobody_can_choose_the_login_of_somebody_else_without_the_secret() -> None:
    """The number is inside the signed part. Changed by hand, the signature is wrong."""
    mine = create_token(
        USER_ID, TokenType.ACCESS, lifetime=timedelta(minutes=5), secret=SECRET, visitor_id=uuid4()
    )
    forged = sign({"vis": str(uuid4())}, key="x" * 48)

    assert read_token(mine, TokenType.ACCESS, secret=SECRET).visitor_id is not None
    with pytest.raises(InvalidTokenError):
        read_token(forged, TokenType.ACCESS, secret=SECRET)


@pytest.mark.parametrize("visitor", ["", "not-a-uuid", 7, ["a"]])
def test_damaged_login_number_is_refused(visitor: object) -> None:
    with pytest.raises(InvalidTokenError):
        read_token(sign({"vis": visitor}), TokenType.ACCESS, secret=SECRET)
