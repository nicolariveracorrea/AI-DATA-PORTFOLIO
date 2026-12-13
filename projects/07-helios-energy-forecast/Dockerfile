# syntax=docker/dockerfile:1.7
FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/src \
    TF_CPP_MIN_LOG_LEVEL=2

WORKDIR /app

# libgomp1 es requerido por TensorFlow CPU en Debian slim.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

COPY src ./src
COPY scripts ./scripts
COPY powerbi ./powerbi
COPY README.md Makefile ./

RUN useradd --create-home --uid 10001 helios \
    && chown -R helios:helios /app

USER helios
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

CMD ["uvicorn", "helios.api.main:app", "--host", "0.0.0.0", "--port", "8000"]

FROM runtime AS test
USER root
COPY requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt \
    && chown -R helios:helios /app
COPY tests ./tests
COPY pyproject.toml ./
USER helios
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"]

# Etapa final por defecto: runtime (sin dependencias de test).
FROM runtime AS final
