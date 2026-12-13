"""Contrato de features y pipeline de preprocesamiento/estimador scikit-learn."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

ID_COLUMN = "customer_id"
TARGET_COLUMN = "churn"

NUMERIC_FEATURES: tuple[str, ...] = (
    "tenure_months",
    "monthly_spend",
    "support_tickets_90d",
    "late_payments_12m",
    "credit_score",
    "utilization_ratio",
    "age",
    "app_logins_30d",
)
CATEGORICAL_FEATURES: tuple[str, ...] = (
    "contract_type",
    "payment_method",
    "region",
)
BOOLEAN_FEATURES: tuple[str, ...] = ("has_discount",)
RAW_FEATURES: tuple[str, ...] = NUMERIC_FEATURES + CATEGORICAL_FEATURES + BOOLEAN_FEATURES

MODEL_KINDS: tuple[str, ...] = ("hist-gradient", "logistic", "random-forest")
DEFAULT_MODEL_KIND = "hist-gradient"


def feature_schema() -> dict[str, list[str]]:
    return {
        "numeric": list(NUMERIC_FEATURES),
        "categorical": list(CATEGORICAL_FEATURES),
        "boolean": list(BOOLEAN_FEATURES),
    }


def build_preprocessor() -> ColumnTransformer:
    numeric_pipeline = Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="median", add_indicator=True)),
            ("scaler", StandardScaler()),
        ]
    )
    categorical_pipeline = Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="most_frequent")),
            (
                "onehot",
                OneHotEncoder(handle_unknown="ignore", sparse_output=False, dtype=np.float64),
            ),
        ]
    )
    return ColumnTransformer(
        transformers=[
            ("numeric", numeric_pipeline, list(NUMERIC_FEATURES)),
            ("categorical", categorical_pipeline, list(CATEGORICAL_FEATURES)),
            ("boolean", SimpleImputer(strategy="most_frequent"), list(BOOLEAN_FEATURES)),
        ],
        remainder="drop",
        verbose_feature_names_out=True,
    )


def build_estimator(model_kind: str = DEFAULT_MODEL_KIND, seed: int = 42) -> Any:
    if model_kind == "logistic":
        return LogisticRegression(
            C=1.0,
            max_iter=2000,
            solver="lbfgs",
            class_weight="balanced",
            random_state=seed,
        )
    if model_kind == "random-forest":
        return RandomForestClassifier(
            n_estimators=300,
            max_depth=12,
            min_samples_leaf=5,
            class_weight="balanced_subsample",
            n_jobs=-1,
            random_state=seed,
        )
    if model_kind == "hist-gradient":
        return HistGradientBoostingClassifier(
            learning_rate=0.08,
            max_iter=300,
            max_leaf_nodes=31,
            l2_regularization=1.0,
            early_stopping=True,
            validation_fraction=0.1,
            class_weight="balanced",
            random_state=seed,
        )
    raise ValueError(f"model_kind desconocido: {model_kind!r}; opciones: {MODEL_KINDS}")


def build_pipeline(model_kind: str = DEFAULT_MODEL_KIND, seed: int = 42) -> Pipeline:
    return Pipeline(
        steps=[
            ("preprocessor", build_preprocessor()),
            ("model", build_estimator(model_kind=model_kind, seed=seed)),
        ]
    )


def prepare_feature_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """Selecciona features en orden canónico y normaliza dtypes para sklearn/MLflow."""
    prepared = frame.loc[:, list(RAW_FEATURES)].copy()
    for column in NUMERIC_FEATURES:
        prepared[column] = pd.to_numeric(prepared[column], errors="coerce").astype(float)
    for column in BOOLEAN_FEATURES:
        prepared[column] = prepared[column].astype(float)
    return prepared


def build_input_frame(records: Sequence[Mapping[str, Any]]) -> pd.DataFrame:
    """Normaliza payloads de la API al dtypes que espera el ColumnTransformer."""
    if not records:
        raise ValueError("se requiere al menos un registro")
    frame = pd.DataFrame(list(records))
    frame = frame.drop(columns=[ID_COLUMN, TARGET_COLUMN], errors="ignore")
    for column in RAW_FEATURES:
        if column not in frame.columns:
            frame[column] = None
    frame = frame.loc[:, list(RAW_FEATURES)]
    for column in NUMERIC_FEATURES:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    return prepare_feature_frame(frame)
