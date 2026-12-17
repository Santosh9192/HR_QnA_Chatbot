"""Create the first Admin account from an interactive prompt.

Run from the backend folder:

    python -m app.scripts.create_admin

No public registration endpoint exists. This script stops when any Admin
account already exists. Passwords are read with getpass and never printed.
"""

from __future__ import annotations

import getpass
import sys
from pathlib import Path

if __package__ in (None, ""):  # Allow direct execution of this file.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.security.passwords import hash_password
from app.services.auth_repository import (
    AdminAlreadyExistsError,
    AuthRepository,
    AuthRepositoryError,
    UserRecord,
    validate_email,
)


def create_first_admin(
    email: str, password: str, repository: AuthRepository | None = None
) -> UserRecord:
    """Validate input, hash the password, and create the first Admin.

    Raises:
        ValueError: The email or password is invalid.
        AdminAlreadyExistsError: An Admin account already exists.
        AuthRepositoryError: The database write failed.
    """
    normalized_email = validate_email(email)
    password_hash = hash_password(password)
    repo = repository or AuthRepository()
    return repo.create_initial_admin(normalized_email, password_hash)


def main(repository: AuthRepository | None = None) -> int:
    """Prompt for credentials and return a process exit code."""
    try:
        email = input("Admin email: ")
        password = getpass.getpass("Admin password: ")
        confirmation = getpass.getpass("Confirm password: ")
    except (EOFError, KeyboardInterrupt):
        print("Cancelled. No account was created.", file=sys.stderr)
        return 1

    if password != confirmation:
        print("Passwords do not match. No account was created.", file=sys.stderr)
        return 1

    try:
        user = create_first_admin(email, password, repository)
    except AdminAlreadyExistsError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (ValueError, AuthRepositoryError) as exc:
        print(f"Could not create admin: {exc}", file=sys.stderr)
        return 1

    print(f"Admin account created for {user.email}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
