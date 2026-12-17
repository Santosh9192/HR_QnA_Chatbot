"""Tests for Argon2id password hashing and verification."""

import pytest
from argon2 import PasswordHasher

from app.security.passwords import hash_password, verify_password


def test_hash_uses_argon2id():
    hashed = hash_password("Correct-Horse-42")

    assert hashed.startswith("$argon2id$")
    assert "Correct-Horse-42" not in hashed


def test_hash_uses_a_new_salt_each_time():
    first = hash_password("Correct-Horse-42")
    second = hash_password("Correct-Horse-42")

    assert first != second
    assert verify_password("Correct-Horse-42", first) is True
    assert verify_password("Correct-Horse-42", second) is True


def test_hash_is_readable_by_argon2_verifier():
    hashed = hash_password("Correct-Horse-42")

    assert PasswordHasher().verify(hashed, "Correct-Horse-42") is True


def test_correct_password_verifies():
    hashed = hash_password("Correct-Horse-42")

    assert verify_password("Correct-Horse-42", hashed) is True


def test_incorrect_password_is_rejected():
    hashed = hash_password("Correct-Horse-42")

    assert verify_password("correct-horse-42", hashed) is False
    assert verify_password("Wrong-Password-1", hashed) is False
    assert verify_password("", hashed) is False


@pytest.mark.parametrize(
    "bad_hash",
    [
        "",
        "   ",
        "not-a-hash",
        "plaintext-password",
        "$argon2id$broken",
        None,
        123,
    ],
)
def test_invalid_stored_hash_returns_false_without_raising(bad_hash):
    assert verify_password("Correct-Horse-42", bad_hash) is False


@pytest.mark.parametrize("bad_password", [None, 123, ["text"]])
def test_non_text_password_returns_false(bad_password):
    hashed = hash_password("Correct-Horse-42")

    assert verify_password(bad_password, hashed) is False


@pytest.mark.parametrize(
    "bad_password",
    ["", "short", "1234567", None, 123, "x" * 1025],
)
def test_hash_password_rejects_invalid_password(bad_password):
    with pytest.raises(ValueError):
        hash_password(bad_password)


def test_hash_password_requires_at_least_eight_characters():
    hashed = hash_password("12345678")

    assert verify_password("12345678", hashed) is True
