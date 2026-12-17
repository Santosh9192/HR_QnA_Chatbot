"""Authentication business logic: login, refresh rotation, logout, access checks.

Passwords are checked with the existing Argon2id helpers. Access tokens are
short-lived JWTs. Refresh tokens are opaque strings; only their SHA-256 hashes
are stored in SQLite. No password, token or cookie value is ever logged.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.config import settings
from app.security.passwords import (
    REGISTRATION_MIN_PASSWORD_LENGTH,
    hash_password,
    verify_password,
)
from app.security.tokens import (
    AccessTokenPayload,
    InvalidTokenError,
    TokenError,
    create_access_token,
    decode_access_token,
    generate_refresh_token,
    hash_refresh_token,
)
from app.services.auth_repository import (
    APPROVAL_APPROVED,
    APPROVAL_PENDING,
    APPROVAL_REJECTED,
    ROLE_EMPLOYEE,
    AuthRepository,
    AuthRepositoryError,
    RefreshSessionExpiredError,
    RefreshSessionNotFoundError,
    RefreshTokenReuseError,
    UserRecord,
    auth_repository,
    normalize_name,
    validate_email,
)

logger = logging.getLogger(__name__)

GENERIC_LOGIN_FAILURE = "Invalid email or password."
GENERIC_REFRESH_FAILURE = "Invalid refresh token."
ACCOUNT_PENDING_DETAIL = "Your account is pending admin approval."
ACCOUNT_REJECTED_DETAIL = "Your account has been rejected by an admin."

# A real Argon2id hash used only to keep unknown-email login timing similar to
# wrong-password timing. The plaintext is not used anywhere and has no account.
_DUMMY_PASSWORD_HASH = (
    "$argon2id$v=19$m=65536,t=3,p=4$o1n+89A84hKh0fDCUZWddw$"
    "StvnzyDvg+KIdAykWqim1SfdOi/9voYfsiuDiB1RvVw"
)

DEFAULT_LOGIN_MAX_ATTEMPTS = 5
DEFAULT_LOGIN_WINDOW_SECONDS = 15 * 60


class AuthServiceError(Exception):
    """Base error for authentication service failures."""


class InvalidCredentialsError(AuthServiceError):
    """The email or password is wrong, or the account is inactive."""


class InvalidAccessTokenError(AuthServiceError):
    """The access token is bad, or the user no longer exists or is inactive."""


class InvalidRefreshTokenError(AuthServiceError):
    """The refresh token is missing, unknown, expired or revoked."""


class ExpiredRefreshTokenError(InvalidRefreshTokenError):
    """The refresh session is past its expiry time."""


class RefreshTokenReuseDetectedError(InvalidRefreshTokenError):
    """A rotated or revoked refresh token was used again."""


class RateLimitExceededError(AuthServiceError):
    """Too many failed login attempts for this key."""

    def __init__(self, retry_after_seconds: int):
        super().__init__("Too many login attempts.")
        self.retry_after_seconds = max(1, int(retry_after_seconds))


class UserNotFoundError(AuthServiceError):
    """The requested user account does not exist."""


class NonEmployeeAccountError(AuthServiceError):
    """The requested action is limited to employee accounts."""


class SelfDeactivationError(AuthServiceError):
    """An admin tried to deactivate their own account."""


class AccountPendingError(AuthServiceError):
    """The account has the correct password, but approval is pending."""


class AccountRejectedError(AuthServiceError):
    """The account has the correct password, but approval was rejected."""


class RegistrationNotFoundError(AuthServiceError):
    """The registration does not exist."""


class InvalidRegistrationStateError(AuthServiceError):
    """The registration is not pending, so it cannot be approved or rejected."""


@dataclass(frozen=True)
class LoginResult:
    """One successful login."""

    user: UserRecord
    access_token: str
    refresh_token: str
    expires_in: int


@dataclass(frozen=True)
class RefreshResult:
    """One successful refresh and rotation."""

    user: UserRecord
    access_token: str
    refresh_token: str
    expires_in: int


class LoginRateLimiter:
    """Small in-memory failed-login limiter.

    Limitations:
        - State lives in one process. A restart clears it.
        - Multiple workers do not share state, so each worker has its own limit.
        - Memory grows with the number of distinct keys until old entries are
          pruned by later checks for the same key.

    This is a basic guard against password guessing. A shared store such as
    Redis or a reverse-proxy limiter is needed for multi-process deployments.
    """

    def __init__(
        self,
        max_attempts: int = DEFAULT_LOGIN_MAX_ATTEMPTS,
        window_seconds: int = DEFAULT_LOGIN_WINDOW_SECONDS,
        clock: Callable[[], float] | None = None,
    ):
        if max_attempts <= 0:
            raise ValueError("max_attempts must be positive.")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be positive.")
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._clock = clock or time.monotonic
        self._attempts: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> deque[float] | None:
        attempts = self._attempts.get(key)
        if attempts is None:
            return None
        cutoff = now - self.window_seconds
        while attempts and attempts[0] <= cutoff:
            attempts.popleft()
        if not attempts:
            self._attempts.pop(key, None)
            return None
        return attempts

    def check(self, key: str, now: float | None = None) -> None:
        """Raise RateLimitExceededError when this key has too many failures."""
        current = self._clock() if now is None else now
        with self._lock:
            attempts = self._prune(key, current)
            if attempts and len(attempts) >= self.max_attempts:
                retry_after = math.ceil(
                    self.window_seconds - (current - attempts[0])
                )
                raise RateLimitExceededError(retry_after)

    def record_failure(self, key: str, now: float | None = None) -> None:
        """Count one failed login attempt."""
        current = self._clock() if now is None else now
        with self._lock:
            attempts = self._attempts.get(key)
            if attempts is None:
                attempts = deque()
                self._attempts[key] = attempts
            cutoff = current - self.window_seconds
            while attempts and attempts[0] <= cutoff:
                attempts.popleft()
            attempts.append(current)

    def reset(self, key: str) -> None:
        """Clear the failed attempts for one key after a successful login."""
        with self._lock:
            self._attempts.pop(key, None)


default_login_rate_limiter = LoginRateLimiter()
default_registration_rate_limiter = LoginRateLimiter()


def _future_expiry_iso() -> str:
    """Return the refresh-session expiry time as an ISO 8601 UTC string."""
    return (
        datetime.now(timezone.utc)
        + timedelta(days=settings.refresh_token_expire_days)
    ).isoformat(timespec="seconds")


class AuthService:
    """Login, token refresh, logout and access-token checks."""

    def __init__(
        self,
        repository: AuthRepository | None = None,
        rate_limiter: LoginRateLimiter | None = None,
        registration_rate_limiter: LoginRateLimiter | None = None,
    ):
        self.repository = repository or auth_repository
        self.rate_limiter = rate_limiter or default_login_rate_limiter
        self.registration_rate_limiter = (
            registration_rate_limiter or default_registration_rate_limiter
        )

    def login(
        self, email: str, password: str, client_key: str | None = None
    ) -> LoginResult:
        """Verify credentials and create an access token and refresh session.

        The error for an unknown email, a wrong password and an inactive
        account is the same, so the response does not reveal which one failed.
        """
        raw_email = email.strip().lower() if isinstance(email, str) else ""
        rate_key = f"{client_key or 'unknown'}:{raw_email[:254]}"
        self.rate_limiter.check(rate_key)

        try:
            normalized_email = validate_email(raw_email)
        except ValueError:
            normalized_email = None

        user = (
            self.repository.get_user_by_email(normalized_email)
            if normalized_email
            else None
        )

        if user is None:
            # Run one hash check so unknown emails take similar time.
            verify_password(
                password if isinstance(password, str) else "",
                _DUMMY_PASSWORD_HASH,
            )
            self.rate_limiter.record_failure(rate_key)
            raise InvalidCredentialsError(GENERIC_LOGIN_FAILURE)

        password_ok = verify_password(
            password if isinstance(password, str) else "", user.password_hash
        )
        if not password_ok or not user.is_active:
            self.rate_limiter.record_failure(rate_key)
            raise InvalidCredentialsError(GENERIC_LOGIN_FAILURE)
        if user.approval_status == APPROVAL_PENDING:
            self.rate_limiter.record_failure(rate_key)
            raise AccountPendingError(ACCOUNT_PENDING_DETAIL)
        if user.approval_status != APPROVAL_APPROVED:
            self.rate_limiter.record_failure(rate_key)
            raise AccountRejectedError(ACCOUNT_REJECTED_DETAIL)

        self.rate_limiter.reset(rate_key)

        access_token = create_access_token(user.id, user.role)
        refresh_token = generate_refresh_token()
        self.repository.create_refresh_session(
            user.id,
            hash_refresh_token(refresh_token),
            _future_expiry_iso(),
        )
        return LoginResult(
            user=user,
            access_token=access_token,
            refresh_token=refresh_token,
            expires_in=settings.access_token_expire_minutes * 60,
        )

    def refresh(self, refresh_token: str | None) -> RefreshResult:
        """Validate and rotate one refresh token, then issue an access token."""
        if not isinstance(refresh_token, str) or not refresh_token.strip():
            raise InvalidRefreshTokenError(GENERIC_REFRESH_FAILURE)

        try:
            token_hash = hash_refresh_token(refresh_token)
        except ValueError as exc:
            raise InvalidRefreshTokenError(GENERIC_REFRESH_FAILURE) from exc

        session = self.repository.get_refresh_session_by_hash(token_hash)
        if session is None:
            raise InvalidRefreshTokenError(GENERIC_REFRESH_FAILURE)

        user = self.repository.get_user_by_id(session.user_id)
        if user is None:
            raise InvalidRefreshTokenError(GENERIC_REFRESH_FAILURE)
        if not user.is_active or user.approval_status != APPROVAL_APPROVED:
            # Deactivated, rejected, or otherwise unapproved accounts must not
            # continue any session.
            self.repository.revoke_all_user_sessions(user.id)
            raise InvalidRefreshTokenError(GENERIC_REFRESH_FAILURE)

        new_refresh_token = generate_refresh_token()
        new_token_hash = hash_refresh_token(new_refresh_token)
        try:
            self.repository.rotate_refresh_session(
                session.id, new_token_hash, _future_expiry_iso()
            )
        except RefreshTokenReuseError as exc:
            logger.warning(
                "Refresh token reuse detected for user '%s'. All active "
                "sessions were revoked.",
                user.id,
            )
            raise RefreshTokenReuseDetectedError(GENERIC_REFRESH_FAILURE) from exc
        except RefreshSessionExpiredError as exc:
            raise ExpiredRefreshTokenError(GENERIC_REFRESH_FAILURE) from exc
        except RefreshSessionNotFoundError as exc:
            raise InvalidRefreshTokenError(GENERIC_REFRESH_FAILURE) from exc

        # Use the role currently stored in the database, not an old claim.
        access_token = create_access_token(user.id, user.role)
        return RefreshResult(
            user=user,
            access_token=access_token,
            refresh_token=new_refresh_token,
            expires_in=settings.access_token_expire_minutes * 60,
        )

    def logout(self, refresh_token: str | None) -> bool:
        """Revoke the refresh session for this token, if one exists."""
        if not isinstance(refresh_token, str) or not refresh_token.strip():
            return False
        try:
            token_hash = hash_refresh_token(refresh_token)
        except ValueError:
            return False
        return self.repository.revoke_refresh_session(token_hash)

    def authenticate_access_token(self, token: str) -> UserRecord:
        """Verify an access token and return the current active user row.

        Raises:
            TokenError: The token is invalid, expired or signing is not configured.
            InvalidAccessTokenError: The user is missing or inactive.
            AuthRepositoryError: The database read failed.
        """
        try:
            payload: AccessTokenPayload = decode_access_token(token)
        except TokenError:
            raise
        user = self.repository.get_user_by_id(payload["sub"])
        if (
            user is None
            or not user.is_active
            or user.approval_status != APPROVAL_APPROVED
        ):
            raise InvalidAccessTokenError("Not authenticated.")
        return user

    def get_user(self, user_id: str) -> UserRecord | None:
        """Return one user row by ID, or None."""
        return self.repository.get_user_by_id(user_id)

    # ------------------------------------------------------------------
    # Public registration and admin approval
    # ------------------------------------------------------------------

    def register_employee(
        self,
        name: str,
        email: str,
        password: str,
        client_key: str | None = None,
    ) -> UserRecord:
        """Create a pending employee account from public registration.

        The role is always employee, the status is always pending, and the
        account is active. No token or session is created here.

        Raises:
            RateLimitExceededError: Too many registration attempts.
            ValueError: The name, email, or password is invalid.
            DuplicateEmailError: The email is already used.
            AuthRepositoryError: The database write failed.
        """
        rate_key = f"register:{client_key or 'unknown'}"
        self.registration_rate_limiter.check(rate_key)
        # Count every attempt, including invalid and duplicate ones.
        self.registration_rate_limiter.record_failure(rate_key)

        checked_name = normalize_name(name)
        if not checked_name:
            raise ValueError("name must be a non-empty string.")
        normalized_email = validate_email(email)
        if not isinstance(password, str) or len(password) < REGISTRATION_MIN_PASSWORD_LENGTH:
            raise ValueError(
                "password must be at least "
                f"{REGISTRATION_MIN_PASSWORD_LENGTH} characters."
            )
        password_hash = hash_password(password)
        return self.repository.create_user(
            normalized_email,
            password_hash,
            role=ROLE_EMPLOYEE,
            is_active=True,
            name=checked_name,
            approval_status=APPROVAL_PENDING,
        )

    def list_pending_registrations(self) -> list[UserRecord]:
        """Return pending employee registrations for admin review."""
        return self.repository.list_pending_registrations()

    def approve_registration(self, user_id: str) -> UserRecord:
        """Approve one pending employee registration.

        Raises:
            RegistrationNotFoundError: The user is not a pending employee.
            InvalidRegistrationStateError: The registration is not pending.
            AuthRepositoryError: The database write failed.
        """
        target = self.repository.get_user_by_id(user_id)
        if target is None or target.role != ROLE_EMPLOYEE:
            raise RegistrationNotFoundError("Registration not found.")
        if target.approval_status != APPROVAL_PENDING:
            raise InvalidRegistrationStateError(
                "Only pending registrations can be approved."
            )
        updated = self.repository.set_approval_status(user_id, APPROVAL_APPROVED)
        if updated is None:
            raise RegistrationNotFoundError("Registration not found.")
        return updated

    def reject_registration(self, user_id: str) -> UserRecord:
        """Reject one pending employee registration and revoke sessions.

        Raises:
            RegistrationNotFoundError: The user is not a pending employee.
            InvalidRegistrationStateError: The registration is not pending.
            AuthRepositoryError: The database write failed.
        """
        target = self.repository.get_user_by_id(user_id)
        if target is None or target.role != ROLE_EMPLOYEE:
            raise RegistrationNotFoundError("Registration not found.")
        if target.approval_status != APPROVAL_PENDING:
            raise InvalidRegistrationStateError(
                "Only pending registrations can be rejected."
            )
        updated = self.repository.set_approval_status(user_id, APPROVAL_REJECTED)
        if updated is None:
            raise RegistrationNotFoundError("Registration not found.")
        return updated

    # ------------------------------------------------------------------
    # Admin user management
    # ------------------------------------------------------------------

    def list_employees(self) -> list[UserRecord]:
        """Return all employee accounts for the admin user list."""
        return self.repository.list_employees()

    def create_employee(
        self,
        email: str,
        password: str,
        created_by: str | None = None,
        name: str = "",
    ) -> UserRecord:
        """Create one approved employee account. The role is always employee.

        Raises:
            ValueError: The email or password is invalid.
            DuplicateEmailError: The email is already used.
            AuthRepositoryError: The database write failed.
        """
        normalized_email = validate_email(email)
        password_hash = hash_password(password)
        return self.repository.create_user(
            normalized_email,
            password_hash,
            role=ROLE_EMPLOYEE,
            created_by=created_by,
            name=name,
            approval_status=APPROVAL_APPROVED,
        )

    def update_employee(
        self,
        acting_admin_id: str,
        user_id: str,
        *,
        is_active: bool | None = None,
        password: str | None = None,
    ) -> UserRecord:
        """Deactivate, reactivate, or reset the password of one employee.

        Raises:
            ValueError: The request or password is invalid.
            UserNotFoundError: The user does not exist.
            SelfDeactivationError: The admin tried to deactivate themselves.
            NonEmployeeAccountError: The target is not an employee account.
            AuthRepositoryError: The database write failed.
        """
        if is_active is None and password is None:
            raise ValueError("Provide is_active or password.")
        if is_active is not None and not isinstance(is_active, bool):
            raise ValueError("is_active must be True or False.")

        target = self.repository.get_user_by_id(user_id)
        if target is None:
            raise UserNotFoundError("User not found.")
        if target.id == acting_admin_id and is_active is False:
            raise SelfDeactivationError(
                "Admins cannot deactivate their own account."
            )
        if target.role != ROLE_EMPLOYEE:
            raise NonEmployeeAccountError(
                "Only employee accounts can be modified here."
            )

        password_hash = None
        if password is not None:
            password_hash = hash_password(password)

        updated = self.repository.update_user(
            user_id, is_active=is_active, password_hash=password_hash
        )
        if updated is None:
            raise UserNotFoundError("User not found.")
        return updated


# Default service for the app. Dependency overrides replace this in tests.
auth_service = AuthService()
