"""Tests for the authentication settings and the env example file."""

from pathlib import Path

import pytest
from dotenv import dotenv_values
from pydantic import ValidationError

from app.config import BASE_DIR, Settings

STRONG_SECRET = "phase1-token-signing-key-0123456789-abcdefghijklmnopqrstuvwxyz"


def test_missing_secret_allows_settings_load_but_has_no_default():
    settings = Settings(_env_file=None, auth_secret_key=None)

    assert settings.auth_secret_key is None


def test_empty_secret_is_treated_as_missing():
    settings = Settings(_env_file=None, auth_secret_key="   ")

    assert settings.auth_secret_key is None


def test_strong_secret_is_accepted():
    settings = Settings(_env_file=None, auth_secret_key=STRONG_SECRET)

    assert settings.auth_secret_key == STRONG_SECRET


@pytest.mark.parametrize(
    "bad_secret",
    [
        "too-short",
        "a" * 64,
        "change-me-change-me-change-me-change-me",
        "your-secret-key-your-secret-key-abcdefgh",
        "placeholder-placeholder-1234567890abcd",
        "example-example-example-1234567890abcd",
        "insecure-insecure-insecure-1234567890ab",
    ],
)
def test_weak_secret_is_rejected(bad_secret):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, auth_secret_key=bad_secret)


def test_token_defaults_and_cookie_placeholders():
    settings = Settings(_env_file=None)

    assert settings.access_token_expire_minutes == 15
    assert settings.refresh_token_expire_days == 7
    assert settings.auth_cookie_name == "hr_refresh_token"
    assert settings.auth_cookie_secure is True
    assert settings.auth_cookie_samesite == "strict"
    assert settings.auth_cookie_path == "/api/auth"
    assert settings.auth_cookie_domain == ""


@pytest.mark.parametrize("bad_minutes", [0, -1, 1441])
def test_invalid_access_expiry_is_rejected(bad_minutes):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, access_token_expire_minutes=bad_minutes)


@pytest.mark.parametrize("bad_days", [0, -1, 366])
def test_invalid_refresh_expiry_is_rejected(bad_days):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, refresh_token_expire_days=bad_days)


def test_cookie_samesite_is_case_insensitive_and_checked():
    settings = Settings(_env_file=None, auth_cookie_samesite="Lax")
    assert settings.auth_cookie_samesite == "lax"

    with pytest.raises(ValidationError):
        Settings(_env_file=None, auth_cookie_samesite="invalid")


def test_cookie_path_must_start_with_slash():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, auth_cookie_path="api/auth")


def test_env_example_parses_and_contains_no_real_secret():
    env_path = BASE_DIR / ".env.example"
    raw = env_path.read_text(encoding="utf-8")
    values = dotenv_values(env_path)

    assert not raw.lstrip().startswith("[TEMPLATE]")
    assert "AUTH_SECRET_KEY" in values
    assert values["AUTH_SECRET_KEY"] == ""
    assert values["ACCESS_TOKEN_EXPIRE_MINUTES"] == "15"
    assert values["REFRESH_TOKEN_EXPIRE_DAYS"] == "7"
    assert values["AUTH_COOKIE_NAME"] == "hr_refresh_token"
    assert values["AUTH_COOKIE_SECURE"] == "true"
    assert values["AUTH_COOKIE_SAMESITE"] == "strict"
    assert values["AUTH_COOKIE_PATH"] == "/api/auth"
    assert values["AUTH_COOKIE_DOMAIN"] == ""
    assert values["AUTH_DEV_MODE"] == "false"

    settings = Settings(_env_file=env_path)
    assert settings.auth_secret_key is None
    assert settings.access_token_expire_minutes == 15


def test_dev_mode_defaults_off_and_disables_secure_cookie_when_enabled():
    production = Settings(_env_file=None)
    assert production.auth_dev_mode is False
    assert production.effective_cookie_secure is True

    development = Settings(_env_file=None, auth_dev_mode=True)
    assert development.effective_cookie_secure is False


def test_wildcard_cors_origin_is_rejected_with_credentials():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, cors_origins="*")

    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            cors_origins="http://localhost:5173, *",
        )
