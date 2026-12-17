"""FastAPI dependencies for bearer access-token authentication.

The token proves who the caller is. The database row supplies the current
role and active flag. A role claim in an old token is never trusted for
authorization.
"""

from __future__ import annotations

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.security.tokens import TokenConfigurationError, TokenError
from app.services.auth_repository import ROLE_ADMIN, UserRecord
from app.services.auth_service import (
    AuthService,
    InvalidAccessTokenError,
    auth_service,
)

_bearer_scheme = HTTPBearer(auto_error=False)

NOT_AUTHENTICATED_DETAIL = "Not authenticated."
ADMIN_REQUIRED_DETAIL = "Admin access is required."
AUTH_NOT_CONFIGURED_DETAIL = "Authentication is not configured."


def get_auth_service() -> AuthService:
    """Return the shared auth service. Tests override this."""
    return auth_service


def _not_authenticated() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=NOT_AUTHENTICATED_DETAIL,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    service: AuthService = Depends(get_auth_service),
) -> UserRecord:
    """Return the active user for a valid Bearer access token.

    Returns 401 for a missing, invalid or expired token, and for a user that
    no longer exists or is inactive.
    """
    if credentials is None or not credentials.credentials.strip():
        raise _not_authenticated()
    if credentials.scheme.lower() != "bearer":
        raise _not_authenticated()

    try:
        return service.authenticate_access_token(credentials.credentials)
    except TokenConfigurationError:
        # The server is missing a signing secret. Do not expose details.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=AUTH_NOT_CONFIGURED_DETAIL,
        )
    except (TokenError, InvalidAccessTokenError):
        raise _not_authenticated()
    except Exception:
        # Do not leak database details. Treat unexpected auth read failures
        # as a failed authentication.
        raise _not_authenticated()


def require_admin(
    user: UserRecord = Depends(get_current_user),
) -> UserRecord:
    """Return the current user only when the database role is admin.

    Returns 403 for a valid authenticated user without the admin role.
    """
    if user.role != ROLE_ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=ADMIN_REQUIRED_DETAIL,
        )
    return user
