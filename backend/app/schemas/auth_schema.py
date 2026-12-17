"""Validated request and response schemas for the authentication API.

These schemas never include password hashes, refresh token hashes or internal
secrets.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.security.passwords import (
    MAX_PASSWORD_LENGTH,
    MIN_PASSWORD_LENGTH,
    REGISTRATION_MIN_PASSWORD_LENGTH,
)

_EMAIL_PATTERN = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


class LoginRequest(BaseModel):
    """Email and password for one login attempt."""

    email: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=1024)

    @field_validator("email")
    @classmethod
    def _trim_email(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("email must not be blank.")
        return trimmed


class UserResponse(BaseModel):
    """Safe public view of one user."""

    id: str
    email: str
    role: Literal["admin", "employee"]


class AccessTokenResponse(BaseModel):
    """Response body for a new access token."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int


class LoginResponse(AccessTokenResponse):
    """Login response: access token plus safe user details."""

    user: UserResponse


class LogoutResponse(BaseModel):
    """Logout confirmation."""

    message: str = "Logged out."


class RegisterRequest(BaseModel):
    """Public employee registration. Client-supplied privilege fields are rejected."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    email: str = Field(min_length=1, max_length=254)
    password: str = Field(
        min_length=REGISTRATION_MIN_PASSWORD_LENGTH,
        max_length=MAX_PASSWORD_LENGTH,
    )

    @field_validator("name")
    @classmethod
    def _trim_name(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("name must not be blank.")
        return trimmed

    @field_validator("email")
    @classmethod
    def _normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not _EMAIL_PATTERN.fullmatch(normalized):
            raise ValueError("email address is not valid.")
        return normalized


class RegistrationResponse(BaseModel):
    """Safe response after public registration. No tokens are included."""

    message: str = "Registration received. Your account is pending admin approval."
    approval_status: Literal["pending"] = "pending"


class AdminUserResponse(BaseModel):
    """Safe admin view of one employee account."""

    id: str
    name: str
    email: str
    role: Literal["admin", "employee"]
    is_active: bool
    approval_status: Literal["pending", "approved", "rejected"]
    created_at: str


class AdminUserListResponse(BaseModel):
    """All employee accounts."""

    users: list[AdminUserResponse]
    total: int


class AdminRegistrationResponse(BaseModel):
    """Safe admin view of one pending registration."""

    id: str
    name: str
    email: str
    created_at: str
    approval_status: Literal["pending"]


class AdminRegistrationListResponse(BaseModel):
    """Pending employee registrations."""

    registrations: list[AdminRegistrationResponse]
    total: int


class AdminUserCreateRequest(BaseModel):
    """Create one employee. Unknown fields such as role are rejected."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=1, max_length=254)
    password: str = Field(
        min_length=MIN_PASSWORD_LENGTH, max_length=MAX_PASSWORD_LENGTH
    )

    @field_validator("email")
    @classmethod
    def _normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not _EMAIL_PATTERN.fullmatch(normalized):
            raise ValueError("email address is not valid.")
        return normalized


class AdminUserUpdateRequest(BaseModel):
    """Update one employee's active flag and/or password.

    Unknown fields such as role are rejected, so role escalation is impossible.
    """

    model_config = ConfigDict(extra="forbid")

    is_active: bool | None = None
    password: str | None = Field(
        default=None,
        min_length=MIN_PASSWORD_LENGTH,
        max_length=MAX_PASSWORD_LENGTH,
    )

    @model_validator(mode="after")
    def _require_one_change(self) -> "AdminUserUpdateRequest":
        if self.is_active is None and self.password is None:
            raise ValueError("Provide is_active or password.")
        return self
