"""Tests for the first Admin bootstrap command."""

import pytest

from app.scripts import create_admin
from app.scripts.create_admin import create_first_admin
from app.security.passwords import verify_password
from app.services.auth_repository import (
    AdminAlreadyExistsError,
    AuthRepository,
)

PASSWORD = "Strong-Admin-Pass-42"


@pytest.fixture()
def repo(tmp_path):
    return AuthRepository(tmp_path / "registry.db")


def test_first_admin_is_created_with_hashed_password_and_lowercase_email(repo):
    admin = create_first_admin("  First.Admin@Example.COM ", PASSWORD, repo)

    assert admin.role == "admin"
    assert admin.email == "first.admin@example.com"
    assert admin.password_hash.startswith("$argon2id$")
    assert admin.password_hash != PASSWORD
    assert PASSWORD not in admin.password_hash
    assert verify_password(PASSWORD, admin.password_hash) is True
    assert repo.count_admins() == 1
    assert repo.count_users() == 1


def test_second_initial_admin_is_refused(repo):
    create_first_admin("first.admin@example.com", PASSWORD, repo)

    with pytest.raises(AdminAlreadyExistsError):
        create_first_admin("second.admin@example.com", "Another-Pass-42", repo)

    assert repo.count_admins() == 1
    assert repo.count_users() == 1


@pytest.mark.parametrize("email", ["bad-email", "", "  "])
def test_invalid_email_creates_no_user(repo, email):
    with pytest.raises(ValueError):
        create_first_admin(email, PASSWORD, repo)

    assert repo.count_users() == 0


@pytest.mark.parametrize("password", ["", "short", None])
def test_invalid_password_creates_no_user(repo, password):
    with pytest.raises(ValueError):
        create_first_admin("admin@example.com", password, repo)

    assert repo.count_users() == 0


def test_cli_creates_admin_without_printing_password(monkeypatch, capsys, repo):
    answers = iter(["New.Admin@Example.com"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    secrets = iter([PASSWORD, PASSWORD])
    monkeypatch.setattr(create_admin.getpass, "getpass", lambda prompt="": next(secrets))

    exit_code = create_admin.main(repo)

    captured = capsys.readouterr()
    assert exit_code == 0
    assert "new.admin@example.com" in captured.out
    assert PASSWORD not in captured.out
    assert PASSWORD not in captured.err
    admin = repo.get_user_by_email("new.admin@example.com")
    assert admin is not None
    assert admin.role == "admin"
    assert verify_password(PASSWORD, admin.password_hash) is True


def test_cli_refuses_second_admin(monkeypatch, capsys, repo):
    create_first_admin("first.admin@example.com", PASSWORD, repo)
    monkeypatch.setattr("builtins.input", lambda prompt="": "second@example.com")
    secrets = iter(["Another-Pass-42", "Another-Pass-42"])
    monkeypatch.setattr(create_admin.getpass, "getpass", lambda prompt="": next(secrets))

    exit_code = create_admin.main(repo)

    captured = capsys.readouterr()
    assert exit_code == 1
    assert "already exists" in captured.err.lower()
    assert "Another-Pass-42" not in captured.out
    assert "Another-Pass-42" not in captured.err
    assert repo.count_admins() == 1
    assert repo.count_users() == 1


def test_cli_password_mismatch_creates_no_user(monkeypatch, capsys, repo):
    monkeypatch.setattr("builtins.input", lambda prompt="": "admin@example.com")
    secrets = iter([PASSWORD, "Different-Pass-42"])
    monkeypatch.setattr(create_admin.getpass, "getpass", lambda prompt="": next(secrets))

    exit_code = create_admin.main(repo)

    captured = capsys.readouterr()
    assert exit_code == 1
    assert "do not match" in captured.err.lower()
    assert PASSWORD not in captured.out
    assert PASSWORD not in captured.err
    assert repo.count_users() == 0


def test_cli_cancel_creates_no_user(monkeypatch, capsys, repo):
    def cancel(prompt=""):
        raise EOFError

    monkeypatch.setattr("builtins.input", cancel)

    exit_code = create_admin.main(repo)

    captured = capsys.readouterr()
    assert exit_code == 1
    assert "no account was created" in captured.err.lower()
    assert repo.count_users() == 0
