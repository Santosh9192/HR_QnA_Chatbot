"""Tests for the settings that point at data folders."""

from pathlib import Path


from app.config import BASE_DIR, Settings


def test_relative_data_paths_resolve_against_the_backend_folder(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    settings = Settings(
        documents_dir=Path("./documents"),
        chroma_dir=Path("./chroma_db"),
        registry_db_path=Path("./registry.db"),
    )

    assert settings.documents_dir == BASE_DIR / "documents"
    assert settings.chroma_dir == BASE_DIR / "chroma_db"
    assert settings.registry_db_path == BASE_DIR / "registry.db"


def test_absolute_data_paths_are_unchanged(tmp_path):
    settings = Settings(
        documents_dir=tmp_path / "docs",
        chroma_dir=tmp_path / "chroma",
        registry_db_path=tmp_path / "registry.db",
    )

    assert settings.documents_dir == tmp_path / "docs"
    assert settings.chroma_dir == tmp_path / "chroma"
    assert settings.registry_db_path == tmp_path / "registry.db"
