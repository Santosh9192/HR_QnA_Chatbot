"""Authentication endpoints: login, refresh, logout and current user.

Access tokens go in the JSON response. The opaque refresh token goes in an
HttpOnly cookie scoped to /api/auth. Cookie-authenticated requests and login
must come from a configured frontend origin.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.auth_dependencies import (
    AUTH_NOT_CONFIGURED_DETAIL,
    get_auth_service,
    get_current_user,
)
from app.config import settings
from app.schemas.auth_schema import (
    AccessTokenResponse,
    LoginRequest,
    LoginResponse,
    LogoutResponse,
    RegisterRequest,
    RegistrationResponse,
    UserResponse,
)
from app.security.tokens import TokenConfigurationError
from app.services.auth_repository import (
    AuthRepositoryError,
    DuplicateEmailError,
    UserRecord,
)
from app.services.auth_service import (
    ACCOUNT_PENDING_DETAIL,
    ACCOUNT_REJECTED_DETAIL,
    GENERIC_REFRESH_FAILURE,
    AccountPendingError,
    AccountRejectedError,
    AuthService,
    InvalidCredentialsError,
    InvalidRefreshTokenError,
    RateLimitExceededError,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth"])

INVALID_ORIGIN_DETAIL = "Invalid request origin."
INVALID_CREDENTIALS_DETAIL = "Invalid email or password."
RATE_LIMIT_DETAIL = "Too many login attempts. Please wait and try again."
REGISTRATION_RATE_LIMIT_DETAIL = (
    "Too many registration attempts. Please wait and try again."
)
DUPLICATE_REGISTRATION_DETAIL = "A user with this email already exists."
INVALID_REGISTRATION_DETAIL = "The registration details are invalid."
AUTH_UNAVAILABLE_DETAIL = (
    "The authentication service is unavailable. Please try again later."
)


def _normalize_origin(value: str) -> str:
    return value.strip().rstrip("/").lower()


def _require_allowed_origin(request: Request) -> None:
    """Reject requests whose Origin is missing or not a configured origin."""
    origin = request.headers.get("origin")
    allowed = {
        _normalize_origin(item) for item in settings.cors_origin_list if item.strip()
    }
    if not origin or _normalize_origin(origin) not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=INVALID_ORIGIN_DETAIL,
        )


def _refresh_cookie_max_age() -> int:
    return settings.refresh_token_expire_days * 24 * 60 * 60


def _set_refresh_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=settings.auth_cookie_name,
        value=token,
        max_age=_refresh_cookie_max_age(),
        path=settings.auth_cookie_path,
        domain=settings.auth_cookie_domain or None,
        secure=settings.effective_cookie_secure,
        httponly=True,
        samesite=settings.auth_cookie_samesite,
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        key=settings.auth_cookie_name,
        path=settings.auth_cookie_path,
        domain=settings.auth_cookie_domain or None,
        secure=settings.effective_cookie_secure,
        httponly=True,
        samesite=settings.auth_cookie_samesite,
    )


def _user_response(user: UserRecord) -> UserResponse:
    return UserResponse(id=user.id, email=user.email, role=user.role)


def _client_key(request: Request) -> str:
    """Use the direct client address for the in-memory login limiter.

    Forwarded headers are not trusted here because a client can spoof them.
    Put a trusted proxy limiter in front for multi-worker deployments.
    """
    return request.client.host if request.client else "unknown"


@router.post(
    "/register",
    response_model=RegistrationResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        403: {"description": "Origin is not allowed."},
        409: {"description": "Email already exists."},
        422: {"description": "Invalid registration details."},
        429: {"description": "Too many registration attempts."},
    },
)
def register(
    payload: RegisterRequest,
    request: Request,
    service: AuthService = Depends(get_auth_service),
) -> RegistrationResponse:
    """Register a pending employee account. No token or cookie is issued."""
    _require_allowed_origin(request)
    try:
        service.register_employee(
            payload.name,
            payload.email,
            payload.password,
            client_key=_client_key(request),
        )
    except RateLimitExceededError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=REGISTRATION_RATE_LIMIT_DETAIL,
            headers={"Retry-After": str(exc.retry_after_seconds)},
        )
    except DuplicateEmailError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=DUPLICATE_REGISTRATION_DETAIL,
        )
    except ValueError:
        raise HTTPException(
            status_code=422,  # Unprocessable Content
            detail=INVALID_REGISTRATION_DETAIL,
        )
    except AuthRepositoryError:
        logger.error("Registration could not write authentication data.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=AUTH_UNAVAILABLE_DETAIL,
        )
    return RegistrationResponse()


@router.post(
    "/login",
    response_model=LoginResponse,
    responses={
        401: {"description": "Invalid email or password."},
        403: {"description": "Origin is not allowed."},
        429: {"description": "Too many failed login attempts."},
    },
)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    service: AuthService = Depends(get_auth_service),
) -> LoginResponse:
    """Verify credentials, return an access token and set the refresh cookie."""
    _require_allowed_origin(request)
    try:
        result = service.login(
            payload.email, payload.password, client_key=_client_key(request)
        )
    except RateLimitExceededError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=RATE_LIMIT_DETAIL,
            headers={"Retry-After": str(exc.retry_after_seconds)},
        )
    except InvalidCredentialsError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=INVALID_CREDENTIALS_DETAIL,
        )
    except AccountPendingError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=ACCOUNT_PENDING_DETAIL,
        )
    except AccountRejectedError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=ACCOUNT_REJECTED_DETAIL,
        )
    except TokenConfigurationError:
        logger.error("Authentication signing is not configured.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=AUTH_NOT_CONFIGURED_DETAIL,
        )
    except AuthRepositoryError:
        logger.error("Login could not read or write authentication data.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=AUTH_UNAVAILABLE_DETAIL,
        )

    _set_refresh_cookie(response, result.refresh_token)
    return LoginResponse(
        access_token=result.access_token,
        expires_in=result.expires_in,
        user=_user_response(result.user),
    )


@router.post(
    "/refresh",
    response_model=AccessTokenResponse,
    responses={
        401: {"description": "Refresh token is invalid, expired or revoked."},
        403: {"description": "Origin is not allowed."},
    },
)
def refresh(
    request: Request,
    response: Response,
    service: AuthService = Depends(get_auth_service),
) -> AccessTokenResponse:
    """Rotate the refresh cookie and return a new access token."""
    _require_allowed_origin(request)
    refresh_token = request.cookies.get(settings.auth_cookie_name)
    try:
        result = service.refresh(refresh_token)
    except InvalidRefreshTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=GENERIC_REFRESH_FAILURE,
        )
    except TokenConfigurationError:
        logger.error("Authentication signing is not configured.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=AUTH_NOT_CONFIGURED_DETAIL,
        )
    except AuthRepositoryError:
        logger.error("Refresh could not read or write authentication data.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=AUTH_UNAVAILABLE_DETAIL,
        )

    _set_refresh_cookie(response, result.refresh_token)
    return AccessTokenResponse(
        access_token=result.access_token,
        expires_in=result.expires_in,
    )


@router.post(
    "/logout",
    response_model=LogoutResponse,
    responses={403: {"description": "Origin is not allowed."}},
)
def logout(
    request: Request,
    response: Response,
    service: AuthService = Depends(get_auth_service),
) -> LogoutResponse:
    """Revoke the current refresh session and clear the refresh cookie."""
    _require_allowed_origin(request)
    refresh_token = request.cookies.get(settings.auth_cookie_name)
    try:
        service.logout(refresh_token)
    except AuthRepositoryError:
        # Still clear the browser cookie. The server-side session expires on
        # its own; the error is logged for the operator.
        logger.error("Logout could not revoke the refresh session.")
    _clear_refresh_cookie(response)
    return LogoutResponse()


@router.get(
    "/me",
    response_model=UserResponse,
    responses={401: {"description": "Not authenticated."}},
)
def me(user: UserRecord = Depends(get_current_user)) -> UserResponse:
    """Return the current user ID, email and current database role."""
    return _user_response(user)
