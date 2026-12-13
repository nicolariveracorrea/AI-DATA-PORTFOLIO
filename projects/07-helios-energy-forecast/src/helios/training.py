"""Entrenamiento TensorFlow/Keras (GRU) por región y artefactos."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .baseline import seasonal_naive_matrix
from .calendar import temperature_climatology
from .config import Settings
from .domain import get_region
from .features import (
    MODEL_FEATURES,
    TARGET_COLUMN,
    build_feature_frame,
    prepare_region_series,
)
from .metrics import evaluate_forecast, improvement_pct, mae_by_step
from .scaling import StandardScaler
from .windows import temporal_boundaries, temporal_split_windows

DEFAULT_UNITS = (48, 24)


def _require_tensorflow() -> Any:
    os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
    try:
        import tensorflow as tf
    except Exception as exc:  # pragma: no cover - depende del entorno
        raise RuntimeError(
            "TensorFlow no está disponible. Instala `requirements.txt` en Python "
            "3.11 o usa la imagen Docker del proyecto (`make docker-test`)."
        ) from exc
    return tf


def build_model(
    lookback: int,
    n_features: int,
    horizon: int,
    *,
    units: tuple[int, int] = DEFAULT_UNITS,
    dropout: float = 0.15,
    learning_rate: float = 1e-3,
) -> Any:
    """GRU de dos capas con salida multi-step directa."""

    tf = _require_tensorflow()
    model = tf.keras.Sequential(
        [
            tf.keras.Input(shape=(lookback, n_features), name="ventana"),
            tf.keras.layers.GRU(units[0], return_sequences=True, name="gru_1"),
            tf.keras.layers.Dropout(dropout, name="dropout_1"),
            tf.keras.layers.GRU(units[1], name="gru_2"),
            tf.keras.layers.Dropout(dropout, name="dropout_2"),
            tf.keras.layers.Dense(horizon, name="consumo_futuro"),
        ],
        name="helios_gru",
    )
    model.compile(
        optimizer=tf.keras.optimizers.Adam(learning_rate=learning_rate),
        loss="huber",
        metrics=["mae"],
    )
    return model


def _iso(value: Any) -> str:
    return pd.Timestamp(value).isoformat()


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def train_region(
    df: pd.DataFrame,
    region: str,
    settings: Settings,
    *,
    epochs: int | None = None,
    batch_size: int | None = None,
    seed: int | None = None,
    units: tuple[int, int] = DEFAULT_UNITS,
    dropout: float = 0.15,
    learning_rate: float = 1e-3,
    verbose: int = 2,
) -> dict[str, Any]:
    """Entrena una región y guarda modelo, scalers, historia y metadata."""

    tf = _require_tensorflow()
    epochs = settings.epochs if epochs is None else int(epochs)
    batch_size = settings.batch_size if batch_size is None else int(batch_size)
    effective_seed = settings.seed if seed is None else int(seed)
    if epochs < 1 or batch_size < 1:
        raise ValueError("epochs y batch_size deben ser >= 1")

    tf.keras.utils.set_random_seed(effective_seed)
    series = prepare_region_series(df, region)
    featured = build_feature_frame(series, dropna=True)
    if len(featured) < settings.lookback + settings.horizon + 2:
        raise ValueError(
            f"La región {region!r} tiene muy pocas filas con features: {len(featured)}"
        )

    timestamps = pd.to_datetime(featured["timestamp"]).to_numpy()
    train_end, val_end = temporal_boundaries(
        timestamps, settings.train_fraction, settings.val_fraction
    )

    train_rows = featured.iloc[:train_end]
    feature_scaler = StandardScaler.fit(train_rows, MODEL_FEATURES)
    target_scaler = StandardScaler.fit(train_rows, [TARGET_COLUMN])

    features_scaled = feature_scaler.transform(featured)
    target_scaled = target_scaler.transform_array(featured[TARGET_COLUMN].to_numpy())
    windows = temporal_split_windows(
        features_scaled,
        target_scaled,
        timestamps,
        settings.lookback,
        settings.horizon,
        train_fraction=settings.train_fraction,
        val_fraction=settings.val_fraction,
    )
    for split_name in ("train", "val", "test"):
        if windows[split_name].n_windows < 1:
            raise ValueError(
                f"El split {split_name!r} no tiene ventanas para {region!r}; "
                "reduce lookback/horizon o usa un rango de datos más largo."
            )

    artifact_dir = settings.model_dir / "regions" / region
    artifact_dir.mkdir(parents=True, exist_ok=True)
    model_path = artifact_dir / "model.keras"

    model = build_model(
        settings.lookback,
        len(MODEL_FEATURES),
        settings.horizon,
        units=units,
        dropout=dropout,
        learning_rate=learning_rate,
    )
    callbacks = [
        tf.keras.callbacks.EarlyStopping(
            monitor="val_loss",
            patience=3,
            min_delta=1e-5,
            restore_best_weights=True,
            verbose=1 if verbose else 0,
        ),
        tf.keras.callbacks.ReduceLROnPlateau(
            monitor="val_loss",
            factor=0.5,
            patience=2,
            min_lr=1e-5,
            verbose=1 if verbose else 0,
        ),
        tf.keras.callbacks.ModelCheckpoint(
            filepath=str(model_path),
            monitor="val_loss",
            save_best_only=True,
            verbose=0,
        ),
    ]
    history = model.fit(
        windows["train"].X,
        windows["train"].y,
        validation_data=(windows["val"].X, windows["val"].y),
        epochs=epochs,
        batch_size=batch_size,
        shuffle=False,
        callbacks=callbacks,
        verbose=verbose,
    )
    if not model_path.exists():
        model.save(model_path)

    # Evaluación en kWh originales
    test_pred_scaled = model.predict(windows["test"].X, verbose=0)
    test_pred = np.maximum(target_scaler.inverse_transform(test_pred_scaled), 0.0)
    test_true = target_scaler.inverse_transform(windows["test"].y)
    model_metrics = evaluate_forecast(test_true, test_pred)

    target_full = featured[TARGET_COLUMN].to_numpy(dtype=float)
    baseline_matrix = seasonal_naive_matrix(
        target_full,
        windows["test"].starts + settings.lookback,
        settings.horizon,
        season=24,
    )
    baseline_metrics = evaluate_forecast(test_true, baseline_matrix)

    test_start_idx = val_end
    test_end_idx = len(featured) - 1
    train_ts = pd.to_datetime(featured["timestamp"])
    train_series = series[pd.to_datetime(series["timestamp"]) <= train_ts.iloc[train_end - 1]]

    target_scaler.save(artifact_dir / "target_scaler.json")
    feature_scaler.save(artifact_dir / "feature_scaler.json")
    history_tail = series.tail(settings.history_tail_hours).copy()
    history_tail.to_csv(artifact_dir / "history_tail.csv", index=False)

    history_values = {
        metric: [float(value) for value in values]
        for metric, values in history.history.items()
    }
    metadata: dict[str, Any] = {
        "schema_version": 1,
        "region": region,
        "region_label": get_region(region).label,
        "model_version": f"{region}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "framework": "tensorflow",
        "tensorflow_version": tf.__version__,
        "model_file": "model.keras",
        "feature_scaler_file": "feature_scaler.json",
        "target_scaler_file": "target_scaler.json",
        "history_file": "history_tail.csv",
        "feature_columns": list(MODEL_FEATURES),
        "target_column": TARGET_COLUMN,
        "lookback": settings.lookback,
        "horizon": settings.horizon,
        "max_forecast_hours": settings.max_forecast_hours,
        "history_tail_hours": int(len(history_tail)),
        "last_timestamp": _iso(series["timestamp"].max()),
        "data_start": _iso(series["timestamp"].min()),
        "data_end": _iso(series["timestamp"].max()),
        "units": "kWh/h por región (suma de medidores)",
        "seed": effective_seed,
        "model_params": {
            "architecture": (
                f"GRU({units[0]}, return_sequences=True) -> Dropout -> "
                f"GRU({units[1]}) -> Dense({settings.horizon})"
            ),
            "units": list(units),
            "dropout": dropout,
            "learning_rate": learning_rate,
            "loss": "huber",
            "batch_size": batch_size,
            "epochs_requested": epochs,
            "epochs_run": int(len(history.history.get("loss", []))),
            "trainable_params": int(model.count_params()),
        },
        "split": {
            "method": "cronológico por timestamps, ventanas dentro de cada segmento",
            "train_fraction": settings.train_fraction,
            "val_fraction": settings.val_fraction,
            "train_rows": int(train_end),
            "val_rows": int(val_end - train_end),
            "test_rows": int(len(featured) - val_end),
            "train_start": _iso(train_ts.iloc[0]),
            "train_end": _iso(train_ts.iloc[train_end - 1]),
            "val_end": _iso(train_ts.iloc[val_end - 1]),
            "test_start": _iso(train_ts.iloc[test_start_idx]),
            "test_end": _iso(train_ts.iloc[test_end_idx]),
            "train_windows": windows["train"].n_windows,
            "val_windows": windows["val"].n_windows,
            "test_windows": windows["test"].n_windows,
        },
        "metrics": {
            **model_metrics,
            "mae_by_step": mae_by_step(test_true, test_pred),
        },
        "baseline": {
            "name": "seasonal_naive_24h",
            "description": "Repite las 24 h previas al inicio de cada ventana.",
            **baseline_metrics,
        },
        "comparison": {
            "mae_improvement_pct": improvement_pct(
                float(baseline_metrics["mae"]), float(model_metrics["mae"])
            ),
            "rmse_improvement_pct": improvement_pct(
                float(baseline_metrics["rmse"]), float(model_metrics["rmse"])
            ),
        },
        "temperature_climatology": temperature_climatology(train_series),
        "training_history": history_values,
        "notes": [
            "Modelo entrenado sobre la suma regional de medidores.",
            "La inferencia recursiva reutiliza predicciones como historia reciente.",
            "El baseline estacional es la referencia mínima, no un modelo de producción.",
        ],
    }
    _write_json(artifact_dir / "metadata.json", metadata)

    tf.keras.backend.clear_session()
    return {
        "region": region,
        "model_version": metadata["model_version"],
        "artifact_dir": str(artifact_dir),
        "metrics": model_metrics,
        "baseline": baseline_metrics,
        "comparison": metadata["comparison"],
        "split": metadata["split"],
        "epochs_run": metadata["model_params"]["epochs_run"],
    }


def train_all(
    df: pd.DataFrame,
    settings: Settings,
    *,
    regions: list[str] | tuple[str, ...] | None = None,
    epochs: int | None = None,
    batch_size: int | None = None,
    seed: int | None = None,
    verbose: int = 2,
) -> dict[str, Any]:
    """Entrena todas las regiones solicitadas y publica registry + metrics."""

    region_keys = list(regions or settings.regions)
    if not region_keys:
        raise ValueError("Debes indicar al menos una región")
    absent = [region for region in region_keys if region not in set(df["region"])]
    if absent:
        raise ValueError(f"Regiones sin datos: {absent}")
    settings.ensure_directories()

    results: dict[str, Any] = {}
    for region in region_keys:
        if verbose:
            print(f"[HELIOS] Entrenando región: {region}")
        results[region] = train_region(
            df,
            region,
            settings,
            epochs=epochs,
            batch_size=batch_size,
            seed=seed,
            verbose=verbose,
        )

    summary_regions: dict[str, Any] = {}
    for region, result in results.items():
        artifact_dir = Path(result["artifact_dir"]).resolve()
        try:
            relative_artifact = artifact_dir.relative_to(settings.model_dir.resolve()).as_posix()
        except ValueError:
            relative_artifact = f"regions/{region}"
        artifact_metadata = json.loads(
            (artifact_dir / "metadata.json").read_text(encoding="utf-8")
        )
        summary_regions[region] = {
            "artifact_dir": relative_artifact,
            "model_version": result["model_version"],
            "metrics": result["metrics"],
            "baseline": result["baseline"],
            "comparison": result["comparison"],
            "last_timestamp": artifact_metadata["last_timestamp"],
            "horizon": settings.horizon,
            "lookback": settings.lookback,
        }

    mean_mae = float(np.mean([result["metrics"]["mae"] for result in results.values()]))
    mean_rmse = float(np.mean([result["metrics"]["rmse"] for result in results.values()]))
    mean_mape = float(np.mean([result["metrics"]["mape"] for result in results.values()]))
    baseline_mae = float(
        np.mean([result["baseline"]["mae"] for result in results.values()])
    )
    registry = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "lookback": settings.lookback,
        "horizon": settings.horizon,
        "max_forecast_hours": settings.max_forecast_hours,
        "feature_columns": list(MODEL_FEATURES),
        "target_column": TARGET_COLUMN,
        "summary": {
            "n_regions": len(results),
            "mean_mae": mean_mae,
            "mean_rmse": mean_rmse,
            "mean_mape": mean_mape,
            "baseline_mean_mae": baseline_mae,
            "mae_improvement_pct": improvement_pct(baseline_mae, mean_mae),
        },
        "regions": summary_regions,
    }
    metrics_payload = {
        "generated_at": registry["generated_at"],
        "lookback": settings.lookback,
        "horizon": settings.horizon,
        "summary": registry["summary"],
        "regions": {
            region: {
                "metrics": result["metrics"],
                "baseline": result["baseline"],
                "comparison": result["comparison"],
                "split": result["split"],
                "epochs_run": result["epochs_run"],
            }
            for region, result in results.items()
        },
    }
    _write_json(settings.registry_path, registry)
    _write_json(settings.metrics_path, metrics_payload)
    return {"registry": registry, "metrics": metrics_payload, "results": results}
