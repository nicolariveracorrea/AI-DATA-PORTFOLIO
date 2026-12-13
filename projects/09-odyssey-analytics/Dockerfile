FROM python:3.11-slim

LABEL org.opencontainers.image.title="ODYSSEY Analytics"
LABEL org.opencontainers.image.description="dbt + DuckDB local demo for the ODYSSEY BI project"
LABEL org.opencontainers.image.source="https://example.invalid/odyssey"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DBT_SEND_ANONYMOUS_USAGE_STATS=false \
    DBT_PROFILES_DIR=/app/odyssey

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends make \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --upgrade pip \
    && pip install -r requirements.txt

COPY odyssey ./odyssey
COPY scripts ./scripts
COPY powerbi ./powerbi
COPY Makefile README.md ./

RUN useradd --create-home --uid 10001 odyssey \
    && chown -R odyssey:odyssey /app

USER odyssey

# Ejecuta la demo completa: seeds + modelos + tests en DuckDB.
CMD ["sh", "-c", "cd odyssey && dbt deps && dbt build --target dev --no-use-colors"]
