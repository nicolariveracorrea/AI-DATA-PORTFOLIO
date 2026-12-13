# CHRONOS exporter: imagen mínima, sin dependencias externas.
FROM python:3.12-alpine

ARG APP_UID=10001
ARG APP_GID=10001
RUN addgroup -S -g "${APP_GID}" chronos \
    && adduser -S -u "${APP_UID}" -G chronos -h /app -s /sbin/nologin chronos

WORKDIR /app
COPY chronos_exporter.py /app/chronos_exporter.py

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CHRONOS_PORT=19100 \
    CHRONOS_STATE_FILE=/var/lib/chronos/etl_state.json \
    CHRONOS_STATE_MAX_AGE_SECONDS=300 \
    CHRONOS_DISK_PATH=/host/root \
    CHRONOS_PROC_PATH=/host/proc

USER chronos
EXPOSE 19100

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:19100/healthz', timeout=2).read()" || exit 1

ENTRYPOINT ["python3", "/app/chronos_exporter.py"]
