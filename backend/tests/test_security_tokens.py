"""Tests for JWT access tokens and opaque refresh tokens."""

import hashlib
from datetime import datetime, timedelta, timezone

import jwt
import pytest

from app.config import settings
from app.security.tokens import (
    ExpiredTokenError,
    InvalidTokenError,
    TokenConfigurationError,
    create_access_token,
    decode_access_token,
    generate_refresh_token,
    hash_refresh_token,
)

SECRET_A = "phase1-token-signing-key-0123456789-abcdefghijklmnopqrstuvwxyz"
SECRET_B = "another-signing-key-9876543210-zyxwvutsrqponmlkjihgfedcba"


@pytest.fixture(autouse=True)
def configured_secret(monkeypatch):
    monkeypatch.setattr(settings, "auth_secret_key", SECRET_A)


def test_access_token_round_trip_contains_expected_claims():
    now = datetime.now(timezone.utc) - timedelta(minutes=1)
    token = create_access_token("user-123", "employee", now=now)

    payload = decode_access_token(token)

    assert payload["sub"] == "user-123"
    assert payload["role"] == "employee"
    assert payload["type"] == "access"
    assert payload["iat"] == int(now.timestamp())
    assert payload["exp"] == int((now + timedelta(minutes=15)).timestamp())
    assert payload["exp"] - payload["iat"] == 15 * 60
    assert payload["jti"]


@pytest.mark.parametrize("role", ["admin", "employee"])
def test_both_roles_can_be_encoded_and_decoded(role):
    token = create_access_token("user-123", role)

    assert decode_access_token(token)["role"] == role


def test_token_uses_hs256_and_configured_secret():
    token = create_access_token("user-123", "admin")

    assert jwt.get_unverified_header(token)["alg"] == "HS256"
    payload = jwt.decode(token, SECRET_A, algorithms=["HS256"])
    assert payload["sub"] == "user-123"


def test_expired_token_is_rejected():
    issued = datetime.now(timezone.utc) - timedelta(minutes=30)
    token = create_access_token("user-123", "employee", now=issued)

    with pytest.raises(ExpiredTokenError):
        decode_access_token(token)


def test_invalid_signature_is_rejected(monkeypatch):
    token = create_access_token("user-123", "employee")
    monkeypatch.setattr(settings, "auth_secret_key", SECRET_B)

    with pytest.raises(InvalidTokenError) as error:
        decode_access_token(token)

    assert not isinstance(error.value, ExpiredTokenError)


def test_tampered_token_is_rejected():
    token = create_access_token("user-123", "employee")
    head, payload, signature = token.split(".")
    tampered = f"{head}.{payload}.{signature[:-2]}xx"

    with pytest.raises(InvalidTokenError):
        decode_access_token(tampered)


@pytest.mark.parametrize("bad_token", ["", "   ", "not-a-jwt", None, 123])
def test_malformed_token_is_rejected(bad_token):
    with pytest.raises(InvalidTokenError):
        decode_access_token(bad_token)


def test_token_with_wrong_type_is_rejected():
    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {
            "sub": "user-123",
            "role": "admin",
            "type": "refresh",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=15)).timestamp()),
            "jti": "abc",
        },
        SECRET_A,
        algorithm="HS256",
    )

    with pytest.raises(InvalidTokenError):
        decode_access_token(token)


def test_missing_secret_fails_safely(monkeypatch):
    monkeypatch.setattr(settings, "auth_secret_key", None)

    with pytest.raises(TokenConfigurationError):
        create_access_token("user-123", "admin")

    token = jwt.encode(
        {"sub": "user-123", "role": "admin", "type": "access"},
        SECRET_A,
        algorithm="HS256",
    )
    with pytest.raises(TokenConfigurationError):
        decode_access_token(token)


def test_weak_secret_fails_safely(monkeypatch):
    monkeypatch.setattr(settings, "auth_secret_key", "short")

    with pytest.raises(TokenConfigurationError):
        create_access_token("user-123", "admin")


@pytest.mark.parametrize(
    ("subject", "role"),
    [("", "admin"), ("   ", "admin"), (None, "admin"), ("user", "owner"), ("user", "")],
)
def test_invalid_token_input_is_rejected(subject, role):
    with pytest.raises(ValueError):
        create_access_token(subject, role)


def test_non_positive_expiry_is_rejected():
    with pytest.raises(ValueError):
        create_access_token(
            "user-123", "admin", expires_delta=timedelta(seconds=0)
        )


def test_refresh_tokens_are_random_and_long():
    first = generate_refresh_token()
    second = generate_refresh_token()

    assert first != second
    assert len(first) >= 48
    assert first.strip() == first


def test_refresh_token_hash_is_sha256_hex():
    token = generate_refresh_token()

    hashed = hash_refresh_token(token)

    assert hashed != token
    assert len(hashed) == 64
    assert all(character in "0123456789abcdef" for character in hashed)
    assert hashed == hashlib.sha256(token.encode("utf-8")).hexdigest()
    assert hash_refresh_token(token) == hashed


def test_different_refresh_tokens_have_different_hashes():
    assert hash_refresh_token(generate_refresh_token()) != hash_refresh_token(
        generate_refresh_token()
    )


@pytest.mark.parametrize("bad_token", ["", "   ", None, 42])
def test_hash_refresh_token_rejects_bad_input(bad_token):
    with pytest.raises(ValueError):
        hash_refresh_token(bad_token)
