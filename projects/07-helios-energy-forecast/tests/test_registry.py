from __future__ import annotations

from pathlib import Path

from helios.registry import ModelRegistry


def test_empty_registry_is_degraded(tmp_path: Path) -> None:
    registry = ModelRegistry(tmp_path / "models")
    assert registry.regions == []
    status = registry.status()
    assert status["status"] == "degraded"
    assert "make train" in status["detail"]


def test_corrupt_registry_does_not_crash(tmp_path: Path) -> None:
    model_dir = tmp_path / "models"
    model_dir.mkdir()
    (model_dir / "registry.json").write_text("{no-json", encoding="utf-8")
    registry = ModelRegistry(model_dir)
    assert registry.regions == []
    assert "registry" in registry.errors
