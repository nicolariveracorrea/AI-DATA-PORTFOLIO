from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from helios.scaling import StandardScaler


def test_scaler_fit_transform_roundtrip(tmp_path: Path) -> None:
    frame = pd.DataFrame({"a": [1.0, 2.0, 3.0, 4.0], "b": [10.0, 10.0, 10.0, 10.0]})
    scaler = StandardScaler.fit(frame, ["a", "b"])
    transformed = scaler.transform(frame)
    assert transformed.shape == (4, 2)
    assert transformed[:, 0].mean() == pytest.approx(0.0, abs=1e-6)
    assert transformed[:, 0].std() == pytest.approx(1.0, abs=1e-6)
    # Columna constante: std se reemplaza por 1 y la media se resta.
    np.testing.assert_allclose(transformed[:, 1], 0.0, atol=1e-6)

    target = StandardScaler.fit(frame, ["a"])
    scaled = target.transform_array([1.0, 2.0, 3.0, 4.0])
    restored = target.inverse_transform(scaled)
    np.testing.assert_allclose(restored, [1.0, 2.0, 3.0, 4.0], rtol=1e-6)

    path = tmp_path / "scaler.json"
    scaler.save(path)
    loaded = StandardScaler.load(path)
    assert loaded.columns == ("a", "b")
    np.testing.assert_allclose(loaded.transform(frame), transformed)
    assert json.loads(path.read_text())["version"] == 1


def test_scaler_rejects_nan_and_missing_columns() -> None:
    frame = pd.DataFrame({"a": [1.0, np.nan]})
    with pytest.raises(ValueError, match="NaN"):
        StandardScaler.fit(frame, ["a"])
    scaler = StandardScaler.fit(pd.DataFrame({"a": [1.0, 2.0]}), ["a"])
    with pytest.raises(ValueError, match="Faltan columnas"):
        scaler.transform(pd.DataFrame({"b": [1.0]}))
    with pytest.raises(ValueError, match="una columna"):
        StandardScaler.fit(pd.DataFrame({"a": [1.0], "b": [2.0]}), ["a", "b"]).transform_array([1.0])


def test_scaler_from_invalid_payload() -> None:
    with pytest.raises(ValueError, match="StandardScaler"):
        StandardScaler.from_dict({"type": "otro"})
