from __future__ import annotations

import pytest

from app.config import Settings

SECRET = "super-secreto-123"


def test_settings_validation() -> None:
    with pytest.raises(ValueError):
        Settings(embedding_dimension=768)
    with pytest.raises(ValueError):
        Settings(chunk_size=100, chunk_overlap=100)
    with pytest.raises(ValueError):
        Settings(min_similarity=1.5)
    with pytest.raises(ValueError):
        Settings(default_top_k=11, max_top_k=10)
    with pytest.raises(ValueError):
        Settings(rate_limit_per_minute=-1)


def test_settings_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EMBEDDING_BACKEND", "hash")
    monkeypatch.setenv("CHUNK_SIZE", "500")
    monkeypatch.setenv("MIN_SIMILARITY", "0.35")
    monkeypatch.setenv("API_KEY", SECRET)
    monkeypatch.setenv("AUTO_INGEST", "true")
    settings = Settings.from_env()
    assert settings.embedding_backend == "hash"
    assert settings.chunk_size == 500
    assert settings.min_similarity == 0.35
    assert settings.api_key == SECRET
    assert settings.auto_ingest is True


def test_secrets_are_not_in_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", f"postgresql://user:{SECRET}@db:5432/vector")
    monkeypatch.setenv("API_KEY", SECRET)
    monkeypatch.setenv("OPENAI_API_KEY", SECRET)
    settings = Settings.from_env()
    representation = repr(settings)
    assert SECRET not in representation


def test_invalid_env_number(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHUNK_SIZE", "no-es-numero")
    with pytest.raises(ValueError):
        Settings.from_env()
