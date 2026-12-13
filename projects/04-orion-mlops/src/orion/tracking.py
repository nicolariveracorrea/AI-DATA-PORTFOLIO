"""Tracking MLflow, registro de modelos y guardado local versionado."""

from __future__ import annotations

import contextlib
import platform
import shutil
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

import mlflow
import numpy as np
import pandas as pd
import sklearn
from mlflow.models import infer_signature
from mlflow.tracking import MlflowClient

from orion import __version__
from orion.data import DATASET_VERSION
from orion.features import feature_schema
from orion.training import TrainingResult
from orion.utils import dump_json, git_sha, json_safe, utc_stamp


def _local_artifact_root(artifact_root: str | None) -> str | None:
    if not artifact_root:
        return None
    parsed = urlparse(artifact_root)
    if parsed.scheme == "file":
        Path(unquote(parsed.path)).mkdir(parents=True, exist_ok=True)
        return artifact_root
    if "://" not in artifact_root:
        path = Path(artifact_root).expanduser().resolve()
        path.mkdir(parents=True, exist_ok=True)
        return path.as_uri()
    return artifact_root


# Tipos internos de sklearn que skops marca como no confiables. Solo se habilitan
# para artefactos generados por este propio entrenamiento (no se cargan pickles externos).
_SKOPS_TYPES: dict[str, list[str]] = {
    "logistic": ["numpy.dtype"],
    "hist-gradient": [
        "numpy.dtype",
        "sklearn.ensemble._hist_gradient_boosting.predictor.TreePredictor",
    ],
    "random-forest": ["numpy.dtype", "sklearn.tree._tree.Tree"],
}


def skops_trusted_types(model_kind: str) -> list[str]:
    return list(_SKOPS_TYPES.get(model_kind, ["numpy.dtype"]))


def library_versions() -> dict[str, str]:
    return {
        "python": platform.python_version(),
        "mlflow": mlflow.__version__,
        "scikit-learn": sklearn.__version__,
        "pandas": pd.__version__,
        "numpy": np.__version__,
    }


def resolve_artifact_location(tracking_uri: str, artifact_root: str | None) -> str | None:
    """Ubicación de artifacts según backend local o servidor MLflow."""
    if tracking_uri.startswith(("sqlite:", "file:")):
        return _local_artifact_root(artifact_root)
    if tracking_uri.startswith(("http://", "https://")):
        return artifact_root or "mlflow-artifacts:/"
    return artifact_root


def ensure_experiment(
    client: MlflowClient,
    *,
    name: str,
    tracking_uri: str,
    artifact_root: str | None,
) -> str:
    existing = client.get_experiment_by_name(name)
    if existing is not None:
        return existing.experiment_id
    location = resolve_artifact_location(tracking_uri, artifact_root)
    return client.create_experiment(
        name=name,
        artifact_location=location,
        tags={"orion.task": "churn", "orion.framework": "scikit-learn"},
    )


def _log_metrics(result: TrainingResult) -> None:
    flat: dict[str, float] = {"decision_threshold": float(result.threshold)}
    for split, metrics in result.metrics.items():
        for key, value in metrics.items():
            flat[f"{split}_{key}"] = float(value)
    mlflow.log_metrics(flat)


def _feature_importance_csv(result: TrainingResult) -> str:
    lines = ["feature,importance_mean,importance_std"]
    for row in result.feature_importance:
        lines.append(f"{row['feature']},{row['importance_mean']},{row['importance_std']}")
    return "\n".join(lines) + "\n"


def _model_card(metadata: dict[str, Any]) -> str:
    test = metadata["metrics"]["test"]
    validation = metadata["metrics"]["validation"]
    dataset = metadata["dataset"]
    return f"""# Model Card — ORION churn

## Identidad
- Modelo: `{metadata["model_name"]}`
- Versión: `{metadata["model_version"]}`
- Run MLflow: `{metadata["run_id"]}`
- Fuente: `{metadata["source_uri"]}`
- Entrenado: {metadata["trained_at"]}
- Modelo base: `{metadata["training"]["model_kind"]}` (scikit-learn {metadata["library_versions"]["scikit-learn"]})

## Uso previsto
Scoring de propensión a churn para priorización de retención. No debe usarse como
única decisión sobre un cliente ni para denegar crédito. Es un dataset sintético
para demostración técnica.

## Datos
- Dataset: `{DATASET_VERSION}` ({dataset["rows"]} filas, target rate {dataset["target_rate"]})
- SHA-256: `{dataset["sha256"]}`
- Seed: {metadata["training"]["seed"]}
- Splits: train={metadata["training"]["split_sizes"]["train"]},
  validation={metadata["training"]["split_sizes"]["validation"]},
  test={metadata["training"]["split_sizes"]["test"]}

## Métricas (umbral {metadata["threshold"]})
| Split | ROC AUC | PR AUC | Precision | Recall | F1 |
|---|---|---|---|---|---|
| Validación | {validation["roc_auc"]} | {validation["average_precision"]} | {validation["precision"]} | {validation["recall"]} | {validation["f1"]} |
| Test | {test["roc_auc"]} | {test["average_precision"]} | {test["precision"]} | {test["recall"]} | {test["f1"]} |

El umbral se eligió maximizando F1 en validación; test no participa en la selección.

## Límites
- Datos 100% sintéticos; las métricas no extrapolan a producción real.
- Sin monitoreo de drift ni reentrenamiento automático en esta entrega.
- Variables de entrada limitadas a las 12 features del contrato `feature_schema`.
- Revisar equidad por segmentos antes de cualquier uso real.
"""


def log_training_run(
    result: TrainingResult,
    *,
    tracking_uri: str,
    experiment_name: str,
    artifact_root: str | None,
    register: bool,
    registry_name: str,
    registry_alias: str,
    data_profile: dict[str, Any],
    input_example: pd.DataFrame,
    run_tags: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Registra params/métricas/artefactos y, opcionalmente, una versión del modelo."""
    mlflow.set_tracking_uri(tracking_uri)
    client = MlflowClient(tracking_uri=tracking_uri)
    experiment_id = ensure_experiment(
        client,
        name=experiment_name,
        tracking_uri=tracking_uri,
        artifact_root=artifact_root,
    )
    mlflow.set_experiment(experiment_id=experiment_id)

    signature = infer_signature(input_example, result.pipeline.predict(input_example))
    tag_payload = {
        "orion.version": __version__,
        "orion.task": "churn",
        "orion.model_kind": result.model_kind,
        "orion.dataset": DATASET_VERSION,
        "orion.dataset_sha256": result.data_hash,
        "orion.git_sha": git_sha(Path(__file__).resolve().parents[2]),
        **(run_tags or {}),
    }
    with mlflow.start_run(run_name=f"{result.model_kind}-{result.seed}-{utc_stamp()}") as run:
        run_id = run.info.run_id
        mlflow.set_tags({key: str(value) for key, value in tag_payload.items()})
        mlflow.log_params({key: json_safe(value) for key, value in result.params.items()})
        mlflow.log_params(
            {
                "data_rows": result.dataset_rows,
                "data_sha256": result.data_hash,
                "split_train": result.split_sizes["train"],
                "split_validation": result.split_sizes["validation"],
                "split_test": result.split_sizes["test"],
            }
        )
        _log_metrics(result)
        mlflow.log_dict(result.evaluation, "evaluation.json")
        mlflow.log_dict(result.metrics, "metrics.json")
        mlflow.log_dict(data_profile, "data_profile.json")
        mlflow.log_text(_model_card_for_artifacts(result, data_profile), "MODEL_CARD.md")
        if result.feature_importance:
            mlflow.log_text(_feature_importance_csv(result), "feature_importance.csv")
        model_info = mlflow.sklearn.log_model(
            sk_model=result.pipeline,
            name="model",
            signature=signature,
            input_example=input_example,
            registered_model_name=registry_name if register else None,
            pip_requirements=[
                f"scikit-learn=={sklearn.__version__}",
                f"pandas=={pd.__version__}",
                f"numpy=={np.__version__}",
            ],
            skops_trusted_types=skops_trusted_types(result.model_kind),
            tags={"orion.threshold": str(result.threshold)},
        )

    version: str | None = None
    if register:
        version = _resolve_registered_version(client, registry_name, model_info)
        _tag_registered_version(
            client,
            registry_name=registry_name,
            version=version,
            alias=registry_alias,
            result=result,
        )
    return {
        "run_id": run_id,
        "experiment_id": experiment_id,
        "experiment_name": experiment_name,
        "tracking_uri": tracking_uri,
        "model_uri": f"runs:/{run_id}/model",
        "registered_model_name": registry_name if register else None,
        "model_version": version,
        "registry_uri": f"models:/{registry_name}@{registry_alias}"
        if register and version
        else None,
    }


def _resolve_registered_version(client: MlflowClient, registry_name: str, model_info: Any) -> str:
    version = getattr(model_info, "registered_model_version", None)
    if version is not None:
        return str(version)
    versions = client.search_model_versions(f"name = '{registry_name}'")
    if not versions:
        raise RuntimeError(f"MLflow no devolvió versiones para {registry_name!r}")
    return str(max(int(item.version) for item in versions))


def _tag_registered_version(
    client: MlflowClient,
    *,
    registry_name: str,
    version: str,
    alias: str,
    result: TrainingResult,
) -> None:
    threshold = f"{result.threshold:.6f}"
    client.set_model_version_tag(registry_name, version, "orion.threshold", threshold)
    client.set_model_version_tag(
        registry_name, version, "orion.test_roc_auc", f"{result.test_metrics['roc_auc']:.6f}"
    )
    client.set_model_version_tag(
        registry_name,
        version,
        "orion.validation_roc_auc",
        f"{result.validation_metrics['roc_auc']:.6f}",
    )
    client.set_model_version_tag(registry_name, version, "orion.dataset_sha256", result.data_hash)
    client.set_model_version_tag(registry_name, version, "orion.model_kind", result.model_kind)
    client.set_model_version_tag(registry_name, version, "orion.trained_at", result.trained_at)
    client.set_model_version_tag(
        registry_name, version, "orion.features", dump_json(feature_schema())
    )
    client.set_model_version_tag(
        registry_name,
        version,
        "orion.metrics",
        dump_json(json_safe(result.metrics)),
    )
    client.set_model_version_tag(
        registry_name,
        version,
        "orion.library_versions",
        dump_json(library_versions()),
    )
    client.update_model_version(
        name=registry_name,
        version=version,
        description=(
            f"ORION churn {result.model_kind}; test ROC AUC "
            f"{result.test_metrics['roc_auc']}; umbral {threshold}"
        ),
    )
    with contextlib.suppress(Exception):
        client.update_registered_model(
            name=registry_name,
            description="Scoring de churn de ORION (dataset sintético, uso demostrativo).",
        )
    client.set_registered_model_alias(name=registry_name, alias=alias, version=version)


def _model_card_for_artifacts(result: TrainingResult, data_profile: dict[str, Any]) -> str:
    """Model card dentro del run; el metadata final se escribe tras conocer la versión."""
    metadata = {
        "model_name": "orion-churn",
        "model_version": "run",
        "run_id": "ver artifacts de MLflow",
        "source_uri": "run actual",
        "trained_at": result.trained_at,
        "threshold": result.threshold,
        "metrics": result.metrics,
        "dataset": {
            "rows": result.dataset_rows,
            "sha256": result.data_hash,
            "target_rate": data_profile["target_rate"],
        },
        "training": {
            "model_kind": result.model_kind,
            "seed": result.seed,
            "split_sizes": result.split_sizes,
        },
        "library_versions": {"scikit-learn": sklearn.__version__},
    }
    return _model_card(metadata)


def build_metadata(
    result: TrainingResult,
    *,
    run_summary: dict[str, Any],
    data_profile: dict[str, Any],
    registry_name: str,
) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "model_name": registry_name,
        "model_version": run_summary.get("model_version") or "run-local",
        "run_id": run_summary["run_id"],
        "experiment_name": run_summary["experiment_name"],
        "source_uri": run_summary["model_uri"],
        "registry_uri": run_summary.get("registry_uri"),
        "trained_at": result.trained_at,
        "task": "binary_classification",
        "target": "churn",
        "threshold": result.threshold,
        "features": feature_schema(),
        "metrics": result.metrics,
        "params": result.params,
        "training": {
            "model_kind": result.model_kind,
            "seed": result.seed,
            "test_size": result.test_size,
            "validation_size": result.validation_size,
            "split_sizes": result.split_sizes,
        },
        "dataset": {
            "name": DATASET_VERSION,
            "rows": result.dataset_rows,
            "sha256": result.data_hash,
            "target_rate": data_profile["target_rate"],
        },
        "library_versions": library_versions(),
        "git_sha": git_sha(Path(__file__).resolve().parents[2]),
    }


def save_local_model(
    result: TrainingResult,
    metadata: dict[str, Any],
    *,
    output_dir: Path,
    input_example: pd.DataFrame,
) -> Path:
    """Guarda un modelo MLflow local con `metadata.json` y reemplazo atómico."""
    target = output_dir.expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.parent / f".{target.name}.tmp"
    if temporary.exists():
        shutil.rmtree(temporary)
    signature = infer_signature(input_example, result.pipeline.predict(input_example))
    mlflow.sklearn.save_model(
        sk_model=result.pipeline,
        path=str(temporary),
        signature=signature,
        input_example=input_example,
        pip_requirements=[
            f"scikit-learn=={sklearn.__version__}",
            f"pandas=={pd.__version__}",
            f"numpy=={np.__version__}",
        ],
        skops_trusted_types=skops_trusted_types(result.model_kind),
    )
    (temporary / "metadata.json").write_text(dump_json(metadata), encoding="utf-8")
    if target.exists():
        shutil.rmtree(target)
    temporary.rename(target)
    return target
