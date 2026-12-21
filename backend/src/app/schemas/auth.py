"""The shapes of registration, login and token requests."""

import unicodedata
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, SecretStr

# The database accepts only lowercase, so A@x.com and a@x.com are the same account.
Email = Annotated[EmailStr, AfterValidator(str.lower)]


def _require_real_text(password: SecretStr) -> SecretStr:
    r"""JSON can contain half of a character ("\ud800"), which cannot be hashed."""
    try:
        password.get_secret_value().encode()
    except UnicodeEncodeError:
        raise ValueError("Password contains invalid characters") from None
    return password


# SecretStr prints as ****, so a password cannot end up in a log by accident.
# The upper limit stops huge inputs from keeping the server busy.
Password = Annotated[SecretStr, Field(max_length=128), AfterValidator(_require_real_text)]


MAX_NAME_LENGTH = 100
# Control characters, half characters and line ends.
_FORBIDDEN_CATEGORIES = {"Cc", "Cs", "Zl", "Zp"}
# They change the direction of the text around them, so a name could look like another one.
_DIRECTION_MARKS = set("\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")


def _clean_name(name: str) -> str:
    """Accept the names of all countries. There is no list of "correct" characters."""
    name = " ".join(name.split())  # also removes spaces at both ends
    if not any(character.isalpha() for character in name):
        raise ValueError("Enter a name")
    if len(name) > MAX_NAME_LENGTH:
        raise ValueError(f"Use at most {MAX_NAME_LENGTH} characters")
    if any(
        character in _DIRECTION_MARKS or unicodedata.category(character) in _FORBIDDEN_CATEGORIES
        for character in name
    ):
        raise ValueError("The name contains invisible characters that are not allowed")
    return name


FullName = Annotated[str, AfterValidator(_clean_name)]


class _StrictRequest(BaseModel):
    # Unknown fields are refused. Nobody can send "role": "admin" and hope it works.
    model_config = ConfigDict(extra="forbid")


class RegisterRequest(_StrictRequest):
    full_name: FullName
    email: Email
    password: Annotated[Password, Field(min_length=9)]


class LoginRequest(_StrictRequest):
    email: Email
    # No minimum: a short password is simply wrong, and gets the same answer.
    password: Password


class RefreshRequest(_StrictRequest):
    refresh_token: Annotated[SecretStr, Field(max_length=2048)]


class GoogleLoginRequest(_StrictRequest):
    # What Google gives to the page after the click: the ID token. A real one has about
    # 1,200 characters.
    credential: Annotated[SecretStr, Field(min_length=1, max_length=4096)]
    # What our server gave to this page together with the nonce.
    secret: Annotated[SecretStr, Field(min_length=1, max_length=128)]


class GoogleNonceResponse(BaseModel):
    nonce: str  # the page gives it to Google
    secret: str  # the page keeps it in memory, and sends it back with the token
    expires_in: int  # seconds until both stop working


class GoogleProvider(BaseModel):
    client_id: str  # public: Google shows it in the address of its own login window


class AuthProvidersResponse(BaseModel):
    """Which ways to log in exist besides email and password."""

    google: GoogleProvider | None  # None: there is no login with Google
    # False: nobody can make an account here. The pages then offer no registration.
    registration: bool = True


class AccessTokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105 - the kind of token, not a secret
    expires_in: int  # seconds until the access token expires


class TokenPairResponse(AccessTokenResponse):
    refresh_token: str
