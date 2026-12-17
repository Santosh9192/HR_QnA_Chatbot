"""JWT access tokens and opaque refresh tokens.

The access token is short-lived and signed with AUTH_SECRET_KEY. Refresh
tokens are random opaque strings. Only the SHA-256 hash of a refresh token
is stored in the database.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import TypedDict

import jwt

from app.config import settings, validate_auth_secret_key

ALGORITHM = "HS256"
TOKEN_TYPE_ACCESS = "access"
VALID_ROLES = ("admin", "employee")


class TokenError(Exception):
    """Base error for token operations."""


class TokenConfigurationError(TokenError, RuntimeError):
    """AUTH_SECRET_KEY is missing or insecure."""


class InvalidTokenError(TokenError, ValueError):
    """The token is malformed, has a bad signature, or has bad claims."""


class ExpiredTokenError(InvalidTokenError):
    """The token signature is valid, but the token has expired."""


class AccessTokenPayload(TypedDict):
    """Verified claims of an access token."""

    sub: str
    role: str
    type: str
    iat: int
    exp: int
    jti: str


def _secret() -> str:
    """Return the configured signing secret, or fail safely."""
    try:
        return validate_auth_secret_key(settings.auth_secret_key)
    except ValueError as exc:
        raise TokenConfigurationError(str(exc)) from exc


def create_access_token(
    subject: str,
    role: str,
    *,
    expires_delta: timedelta | None = None,
    now: datetime | None = None,
) -> str:
    """Create a signed access token for one user.

    Args:
        subject: The user ID.
        role: "admin" or "employee".
        expires_delta: Optional lifetime override. Default is the configured
            15-minute lifetime.
        now: Optional current time for tests.

    Raises:
        TokenConfigurationError: AUTH_SECRET_KEY is missing or insecure.
        ValueError: The subject, role, or lifetime is invalid.
    """
    if not isinstance(subject, str) or not subject.strip():
        raise ValueError("subject must be a non-empty string.")
    if role not in VALID_ROLES:
        raise ValueError("role must be 'admin' or 'employee'.")

    lifetime = (
        timedelta(minutes=settings.access_token_expire_minutes)
        if expires_delta is None
        else expires_delta
    )
    if not isinstance(lifetime, timedelta):
        raise ValueError("expires_delta must be a timedelta.")
    if lifetime.total_seconds() <= 0:
        raise ValueError("expires_delta must be positive.")

    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        raise ValueError("now must be timezone-aware.")

    issued_at = int(current.timestamp())
    expires_at = int((current + lifetime).timestamp())
    payload = {
        "sub": subject.strip(),
        "role": role,
        "type": TOKEN_TYPE_ACCESS,
        "iat": issued_at,
        "exp": expires_at,
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, _secret(), algorithm=ALGORITHM)


def decode_access_token(token: str) -> AccessTokenPayload:
    """Verify an access token and return its claims.

    Raises:
        TokenConfigurationError: AUTH_SECRET_KEY is missing or insecure.
        ExpiredTokenError: The token has expired.
        InvalidTokenError: The token is malformed, has a bad signature, or
            has invalid claims.
    """
    if not isinstance(token, str) or not token.strip():
        raise InvalidTokenError("Access token is invalid.")

    secret = _secret()
    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=[ALGORITHM],
            options={"require": ["exp", "iat", "sub", "role", "type", "jti"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise ExpiredTokenError("Access token has expired.") from exc
    except jwt.PyJWTError as exc:
        raise InvalidTokenError("Access token is invalid.") from exc

    subject = payload.get("sub")
    role = payload.get("role")
    token_type = payload.get("type")
    issued_at = payload.get("iat")
    expires_at = payload.get("exp")
    token_id = payload.get("jti")

    if (
        not isinstance(subject, str)
        or not subject.strip()
        or role not in VALID_ROLES
        or token_type != TOKEN_TYPE_ACCESS
        or not isinstance(issued_at, int)
        or not isinstance(expires_at, int)
        or not isinstance(token_id, str)
        or not token_id
    ):
        raise InvalidTokenError("Access token is invalid.")

    return AccessTokenPayload(
        sub=subject,
        role=role,
        type=token_type,
        iat=issued_at,
        exp=expires_at,
        jti=token_id,
    )


def generate_refresh_token() -> str:
    """Return a new cryptographically secure opaque refresh token."""
    return secrets.token_urlsafe(48)


def hash_refresh_token(token: str) -> str:
    """Return the SHA-256 hex digest of a refresh token for storage.

    Raises:
        ValueError: The token is empty or not text.
    """
    if not isinstance(token, str) or not token.strip():
        raise ValueError("refresh token must be a non-empty string.")
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
