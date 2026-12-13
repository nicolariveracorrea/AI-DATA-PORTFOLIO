# syntax=docker/dockerfile:1
FROM python:3.11-slim

ARG MLFLOW_VERSION=3.18.1
ARG APP_UID=10001
ARG APP_GID=10001

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    GIT_PYTHON_REFRESH="quiet" \
    MLFLOW_DISABLE_AGENT_HINT="1"

RUN pip install --no-cache-dir "mlflow==${MLFLOW_VERSION}" \
    && groupadd --system --gid "${APP_GID}" mlflow \
    && useradd --system --uid "${APP_UID}" --gid mlflow --home-dir /home/mlflow --create-home mlflow \
    && mkdir -p /mlflow/artifacts \
    && chown -R mlflow:mlflow /mlflow

USER 10001:10001
EXPOSE 5500
VOLUME ["/mlflow"]

HEALTHCHECK --interval=10s --timeout=5s --start-period=30s --retries=12 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5500/health', timeout=4)"]

CMD ["mlflow", "server", "--host", "0.0.0.0", "--port", "5500", "--backend-store-uri", "sqlite:////mlflow/mlflow.db", "--serve-artifacts", "--artifacts-destination", "/mlflow/artifacts", "--workers", "1"]
