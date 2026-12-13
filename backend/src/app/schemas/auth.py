"""The shapes of registration, login and token requests."""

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


class _StrictRequest(BaseModel):
    # Unknown fields are refused. Nobody can send "role": "admin" and hope it works.
    model_config = ConfigDict(extra="forbid")


class RegisterRequest(_StrictRequest):
    email: Email
    password: Annotated[Password, Field(min_length=12)]


class LoginRequest(_StrictRequest):
    email: Email
    # No minimum: a short password is simply wrong, and gets the same answer.
    password: Password


class RefreshRequest(_StrictRequest):
    refresh_token: Annotated[SecretStr, Field(max_length=2048)]


class AccessTokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105 - the kind of token, not a secret
    expires_in: int  # seconds until the access token expires


class TokenPairResponse(AccessTokenResponse):
    refresh_token: str
