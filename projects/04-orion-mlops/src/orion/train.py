"""CLI de entrenamiento: datos -> sklearn -> MLflow -> registry -> modelo local."""

from __future__ import annotations

import argparse
import json
import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pandas as pd

from orion.config import Settings
from orion.data import (
    DATASET_VERSION,
    DEFAULT_ROWS,
    DEFAULT_SEED,
    generate_dataset,
    load_dataset,
    profile_dataset,
    write_dataset,
)
from orion.features import (
    DEFAULT_MODEL_KIND,
    MODEL_KINDS,
    NUMERIC_FEATURES,
    RAW_FEATURES,
    feature_schema,
    prepare_feature_frame,
)
from orion.logging_config import configure_logging
from orion.tracking import build_metadata, log_training_run, save_local_model
from orion.training import TrainingResult, train_model
from orion.utils import git_sha, redact_uri, utc_now_iso

logger = logging.getLogger("orion.train")


def build_input_example(frame: pd.DataFrame, rows: int = 5) -> pd.DataFrame:
    sample = frame.loc[:, list(RAW_FEATURES)].head(rows).copy()
    for column in NUMERIC_FEATURES:
        median = sample[column].median()
        sample[column] = sample[column].fillna(median)
    for column in ("contract_type", "payment_method", "region"):
        mode = sample[column].mode(dropna=True)
        sample[column] = sample[column].fillna(mode.iloc[0] if not mode.empty else "unknown")
    return prepare_feature_frame(sample)


def run_training(
    *,
    rows: int = DEFAULT_ROWS,
    seed: int = DEFAULT_SEED,
    data_path: Path | None = None,
    write_snapshot: bool = True,
    model_kind: str = DEFAULT_MODEL_KIND,
    test_size: float = 0.15,
    validation_size: float = 0.15,
    tracking_uri: str | None = None,
    experiment_name: str | None = None,
    artifact_root: str | None = None,
    register: bool = True,
    registry_name: str | None = None,
    registry_alias: str | None = None,
    output_dir: Path | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    settings = settings or Settings.from_env()
    tracking_uri = tracking_uri or settings.mlflow_tracking_uri
    experiment_name = experiment_name or settings.experiment_name
    registry_name = registry_name or settings.registry_name
    registry_alias = registry_alias or settings.registry_alias
    output_dir = output_dir or (settings.model_dir / "model")

    if data_path is not None:
        frame = load_dataset(Path(data_path).expanduser())
        if write_snapshot:
            logger.info("Usando dataset existente %s (%s filas)", data_path, len(frame))
    else:
        frame = generate_dataset(n_samples=rows, seed=seed)
        snapshot_path = settings.data_dir / "churn.csv"
        if write_snapshot:
            summary = write_dataset(snapshot_path, n_samples=rows, seed=seed)
            logger.info("Dataset generado en %s (%s filas)", snapshot_path, summary["rows"])

    logger.info(
        "Entrenando model_kind=%s seed=%s filas=%s tracking=%s",
        model_kind,
        seed,
        len(frame),
        redact_uri(tracking_uri),
    )
    result: TrainingResult = train_model(
        frame,
        model_kind=model_kind,
        seed=seed,
        test_size=test_size,
        validation_size=validation_size,
    )
    data_profile = profile_dataset(frame)
    input_example = build_input_example(frame)

    # Solo se usa el artifact root local por defecto si el tracking sigue siendo el local.
    resolved_artifact_root = artifact_root
    if resolved_artifact_root is None and tracking_uri == settings.mlflow_tracking_uri:
        resolved_artifact_root = settings.mlflow_artifact_root

    run_summary = log_training_run(
        result,
        tracking_uri=tracking_uri,
        experiment_name=experiment_name,
        artifact_root=resolved_artifact_root,
        register=register,
        registry_name=registry_name,
        registry_alias=registry_alias,
        data_profile=data_profile,
        input_example=input_example,
        run_tags={"orion.git_sha": git_sha(settings.project_root)},
    )
    metadata = build_metadata(
        result,
        run_summary=run_summary,
        data_profile=data_profile,
        registry_name=registry_name,
    )
    model_path = save_local_model(
        result,
        metadata,
        output_dir=Path(output_dir),
        input_example=input_example,
    )

    summary = {
        "run_id": run_summary["run_id"],
        "experiment": experiment_name,
        "tracking_uri": redact_uri(tracking_uri),
        "model_uri": run_summary["model_uri"],
        "registered": bool(register and run_summary.get("model_version")),
        "registered_model_name": run_summary.get("registered_model_name"),
        "model_version": run_summary.get("model_version"),
        "registry_uri": run_summary.get("registry_uri"),
        "local_model": str(model_path),
        "threshold": result.threshold,
        "metrics": {
            "validation": result.validation_metrics,
            "test": result.test_metrics,
        },
        "dataset": {
            "name": DATASET_VERSION,
            "rows": result.dataset_rows,
            "sha256": result.data_hash,
            "target_rate": data_profile["target_rate"],
        },
        "training": {
            "model_kind": result.model_kind,
            "seed": result.seed,
            "split_sizes": result.split_sizes,
            "completed_at": utc_now_iso(),
        },
        "features": feature_schema(),
        "git_sha": git_sha(settings.project_root),
    }
    logger.info(
        "Run %s | test ROC AUC %.4f | test F1 %.4f | umbral %.4f | modelo local %s",
        run_summary["run_id"],
        result.test_metrics["roc_auc"],
        result.test_metrics["f1"],
        result.threshold,
        model_path,
    )
    return summary


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Entrena y registra el modelo de churn de ORION")
    parser.add_argument("--rows", type=int, default=DEFAULT_ROWS)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--data-path", type=Path, default=None)
    parser.add_argument("--no-write-data", action="store_true", help="No guardar snapshot CSV")
    parser.add_argument("--model-kind", choices=MODEL_KINDS, default=DEFAULT_MODEL_KIND)
    parser.add_argument("--test-size", type=float, default=0.15)
    parser.add_argument("--validation-size", type=float, default=0.15)
    parser.add_argument("--tracking-uri", default=None)
    parser.add_argument("--experiment", default=None)
    parser.add_argument("--artifact-root", default=None)
    parser.add_argument("--register", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--registry-name", default=None)
    parser.add_argument("--registry-alias", default=None)
    parser.add_argument("--output-dir", type=Path, default=None)
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    configure_logging()
    args = parse_args(argv)
    try:
        summary = run_training(
            rows=args.rows,
            seed=args.seed,
            data_path=args.data_path,
            write_snapshot=not args.no_write_data,
            model_kind=args.model_kind,
            test_size=args.test_size,
            validation_size=args.validation_size,
            tracking_uri=args.tracking_uri,
            experiment_name=args.experiment,
            artifact_root=args.artifact_root,
            register=args.register,
            registry_name=args.registry_name,
            registry_alias=args.registry_alias,
            output_dir=args.output_dir,
        )
    except Exception:
        logger.exception("El entrenamiento falló")
        return 1
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
