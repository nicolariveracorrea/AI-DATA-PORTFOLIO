# syntax=docker/dockerfile:1
FROM python:3.11-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /build
COPY requirements.txt ./
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir -r requirements.txt


FROM python:3.11-slim AS runtime

ARG APP_UID=10001
ARG APP_GID=10001

ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONPATH="/app/src" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HOME="/tmp" \
    GIT_PYTHON_REFRESH="quiet" \
    MLFLOW_DISABLE_AGENT_HINT="1" \
    API_HOST="0.0.0.0" \
    API_PORT="8100"

RUN groupadd --system --gid "${APP_GID}" orion \
    && useradd --system --uid "${APP_UID}" --gid orion --home-dir /home/orion --create-home orion

WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
COPY --chown=orion:orion src ./src
RUN mkdir -p /app/models /app/data && chown -R orion:orion /app

USER 10001:10001
EXPOSE 8100

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8100/ready', timeout=4)"]

CMD ["python", "-m", "orion.api"]

LABEL org.opencontainers.image.title="orion-api" \
      org.opencontainers.image.description="Scoring de churn con FastAPI y MLflow" \
      org.opencontainers.image.version="0.1.0"
