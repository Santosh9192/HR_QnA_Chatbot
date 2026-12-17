"""Argon2id password hashing and verification.

Only password hashes are stored. Plaintext passwords are never logged, saved,
or returned by these helpers.
"""

from __future__ import annotations

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from argon2.low_level import Type

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 1024
# Self-registration uses a slightly longer minimum than admin bootstrap.
REGISTRATION_MIN_PASSWORD_LENGTH = 10

# Explicit Argon2id parameters. The resulting hash string records these
# parameters, so that later verification does not depend on this constant.
_hasher = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=4,
    hash_len=32,
    salt_len=16,
    type=Type.ID,
)


def hash_password(password: str) -> str:
    """Return an Argon2id hash of one plaintext password.

    Raises:
        ValueError: The password is missing, too short, too long, or not text.
    """
    if not isinstance(password, str):
        raise ValueError("password must be a string.")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(
            f"password must be at least {MIN_PASSWORD_LENGTH} characters."
        )
    if len(password) > MAX_PASSWORD_LENGTH:
        raise ValueError(
            f"password must be at most {MAX_PASSWORD_LENGTH} characters."
        )
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Return True only when the password matches the stored Argon2 hash.

    A wrong password, an invalid hash, or bad input returns False. This
    function never raises for malformed stored hashes.
    """
    if not isinstance(password, str) or not isinstance(password_hash, str):
        return False
    if not password or not password_hash.strip():
        return False
    try:
        return bool(_hasher.verify(password_hash, password))
    except (VerifyMismatchError, InvalidHashError, VerificationError):
        return False
    except (TypeError, ValueError):
        return False
