# syntax=docker/dockerfile:1.7

FROM python:3.11-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/src

WORKDIR /app

RUN useradd --create-home --uid 1000 --shell /usr/sbin/nologin sentinel \
    && mkdir -p /app/models /app/data \
    && chown -R sentinel:sentinel /app

COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt

COPY --chown=sentinel:sentinel src ./src

USER sentinel
EXPOSE 8000

FROM base AS test

USER root
COPY requirements-dev.txt ./
RUN python -m pip install --no-cache-dir -r requirements-dev.txt
COPY --chown=sentinel:sentinel tests ./tests
COPY --chown=sentinel:sentinel pyproject.toml ./
USER sentinel
CMD ["python", "-m", "pytest", "-q"]

FROM base AS runtime

HEALTHCHECK --interval=30s --timeout=4s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import json,sys,urllib.request; d=json.load(urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)); sys.exit(0 if d.get('status') == 'ok' else 1)"]

STOPSIGNAL SIGTERM
CMD ["uvicorn", "sentinel.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
