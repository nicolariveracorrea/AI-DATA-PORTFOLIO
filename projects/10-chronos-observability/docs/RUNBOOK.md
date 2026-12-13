# CHRONOS — Runbook

Guía de primera respuesta para las alertas de `prometheus/rules/alerts.yml`.
Los anclajes (`#etl-stale`, `#disco`, etc.) coinciden con el label `runbook` de
cada alerta.

## 0. Contexto rápido

```bash
cd /ruta/a/ai-data-portfolio/projects/10-chronos-observability

# Estado del stack
docker compose ps
docker compose logs --tail=100 exporter prometheus grafana alertmanager

# Endpoints
curl -fsS http://127.0.0.1:19100/healthz
curl -fsS http://127.0.0.1:19100/readyz
curl -fsS http://127.0.0.1:19090/-/ready
curl -fsS http://127.0.0.1:19093/-/ready
curl -fsS http://127.0.0.1:13000/api/health

# Healthcheck en seco (no escribe)
./scripts/etl_healthcheck.sh --dry-run

# Estado generado
python3 -m json.tool runtime/etl_state.json | head -80
```

En este entorno el proceso puede no tener el grupo `docker` activo. Si aparece
`permission denied while trying to connect to the Docker daemon`, usar:

```bash
newgrp docker -c 'cd /ruta/10-chronos-observability && docker compose ps'
```

No usar `sudo` para operar el stack.

Consultas útiles (Prometheus API):

```bash
curl -fsS --get --data-urlencode 'query=chronos_etl_jobs_unhealthy' \
  http://127.0.0.1:19090/api/v1/query
curl -fsS --get --data-urlencode 'query=chronos_etl_freshness_seconds' \
  http://127.0.0.1:19090/api/v1/query
curl -fsS --get --data-urlencode 'query=chronos_queue_lagging' \
  http://127.0.0.1:19090/api/v1/query
```

UI: Prometheus `http://localhost:19090`, Alertmanager
`http://localhost:19093`, Grafana `http://localhost:13000` (carpeta CHRONOS).

## 1. ETL stale (`ChronosETLJobStale`, `ChronosETLCriticalJobStale`) <a name="etl-stale"></a>

**Síntoma:** `chronos_etl_freshness_seconds > chronos_etl_freshness_sla_seconds`
para un `etl_job` durante 5m (crítico) o 10m (no crítico).

**Impacto:** datos aguas abajo desactualizados; el job puede estar fallando o
simplemente no ejecutándose.

**Diagnóstico:**

```bash
./scripts/etl_healthcheck.sh --dry-run
python3 -m json.tool runtime/etl_state.json | \
  python3 -c 'import json,sys; d=json.load(sys.stdin); [print(j["name"], j["status"], j["freshness_seconds"], j["last_success_timestamp"], j["last_status"]) for j in d["jobs"]]'
stat -c '%y %n' runtime/sources/* 2>/dev/null
```

Revisar el scheduler/runner real del job (fuera de este proyecto), la fuente y
los logs del ETL. El healthcheck **no** ejecuta jobs.

**Remediación:**

1. Si el scheduler no está corriendo, reactivarlo.
2. Si falló el run, corregir la causa (fuente, permisos, DB) y relanzar.
3. Si es una ventana de mantenimiento, documentarla y silenciar la alerta en
   Alertmanager solo durante la ventana.
4. Si el SLA cambió, actualizar `config/etl_jobs.json` y redesplegar; no editar
   `runtime/etl_state.json` a mano salvo demo.

**Verificación:** `chronos_etl_freshness_seconds` vuelve por debajo del SLA y
`ChronosETLJobStale` se resuelve en Alertmanager.

## 2. Job ETL fallido (`ChronosETLJobFailed`) <a name="etl-failed"></a>

**Síntoma:** `chronos_etl_job_success == 0` durante 5m. Incluye jobs missing,
inválidos o con último estado `failed`/`running`.

**Diagnóstico:**

```bash
cat runtime/jobs/<job>.json
./scripts/etl_healthcheck.sh --dry-run
curl -fsS --get --data-urlencode 'query=chronos_etl_job_success' \
  http://127.0.0.1:19090/api/v1/query
```

**Remediación:** revisar logs del runner, errores de la fuente y dependencias.
No marcar el estado como `success` sin un run real. Si el job se está
reintentando, verificar que `last_run_timestamp` avance y que `running` no quede
colgado más del intervalo esperado (`stuck`).

**Verificación:** último run `success`, `last_success_timestamp` actualizado y
`healthy=1`.

## 3. Job sin éxito registrado (`ChronosETLJobNeverSucceeded`) <a name="etl-never-succeeded"></a>

**Síntoma:** job válido con `last_success_timestamp == 0` durante 15m.

**Diagnóstico:**

```bash
python3 -m json.tool runtime/jobs/<job>.json
python3 - <<'PY'
import json
s=json.load(open('runtime/jobs/<job>.json'))
print(s)
PY
```

**Remediación:** confirmar que el runner escribe `last_success_timestamp` al
terminar bien; si el contrato no se implementó, agregarlo. Para un job nuevo,
ejecutarlo una vez y verificar. Si el state file es de otro job o el nombre está
mal, corregir la configuración.

## 4. Alta tasa de fallos (`ChronosETLHighFailureRate`) <a name="etl-high-failure-rate"></a>

**Síntoma:** `sum by (etl_job) (increase(chronos_etl_failures_total[1h])) >= 3`.

**Diagnóstico:**

```bash
curl -fsS --get --data-urlencode \
  'query=sum by (etl_job) (increase(chronos_etl_failures_total[1h]))' \
  http://127.0.0.1:19090/api/v1/query
cat runtime/jobs/<job>.json
```

**Remediación:** priorizar la causa raíz (fuente corrupta, timeout, credenciales,
schema drift). Revisar reintentos: no reintentar indefinidamente un error
permanente. Si el contador se reinició por un reset legítimo, `increase` lo
maneja pero el valor absoluto puede bajar.

## 5. Estado ETL inválido/ausente (`ChronosETLStateInvalid`) <a name="estado-invalido"></a>

**Síntoma:** `chronos_etl_state_valid == 0` durante 5m; `/readyz` devuelve 503.

**Diagnóstico:**

```bash
curl -sS http://127.0.0.1:19100/readyz; echo
python3 -m json.tool runtime/etl_state.json >/dev/null; echo "json=$?"
ls -l runtime/etl_state.json
./scripts/etl_healthcheck.sh --dry-run
```

Causas típicas: healthcheck nunca corrió, JSON truncado por falta de disco,
permisos, schema_version incorrecta, job duplicado o campo numérico inválido.

**Remediación:**

1. Ejecutar `./scripts/etl_healthcheck.sh --dry-run` para ver el error exacto.
2. Corregir config/estado; ejecutar sin `--dry-run`.
3. Verificar escritura atómica y espacio libre (`df -h`).
4. No escribir manualmente JSON parcial; usar el script.

**Verificación:** `chronos_etl_state_valid 1`, `/readyz` 200 y paneles ETL con
datos.

## 6. Healthcheck parado (`ChronosETLStateStale`) <a name="healthcheck-stale"></a>

**Síntoma:** `time() - chronos_healthcheck_last_run_timestamp_seconds > 300`
durante 5m.

**Diagnóstico:**

```bash
crontab -l | grep chronos || true
tail -100 /var/log/chronos-healthcheck.log 2>/dev/null
./scripts/etl_healthcheck.sh --dry-run; echo "exit=$?"
stat -c '%y %n' runtime/etl_state.json
df -h /
```

**Remediación:** reactivar cron, corregir ruta/permisos, liberar disco o
arreglar la config. Ejecutar manualmente una vez. Si el host se reinicia sin
cron persistente, reinstalar la entrada.

## 7. SLO de frescura en riesgo (`ChronosETLFreshnessSLOBreach`) <a name="slo-frescura"></a>

**Síntoma:** `etl_job:chronos_etl_fresh_ratio_1h < 0.95` durante 15m.

**Diagnóstico:**

```bash
curl -fsS --get --data-urlencode 'query=etl_job:chronos_etl_fresh_ratio_1h' \
  http://127.0.0.1:19090/api/v1/query
curl -fsS --get --data-urlencode \
  'query=etl_job:chronos_etl_freshness_seconds:max' \
  http://127.0.0.1:19090/api/v1/query
```

**Remediación:** tratar primero los jobs críticos; revisar presupuesto en
`docs/SLO.md`. Si el burn rate es alto, congelar cambios no críticos y priorizar
la recuperación. Esta alerta puede coexistir con `ETLJobStale`; no duplicar
investigación.

## 8. Backlog de cola (`ChronosQueueBacklog`) <a name="queue-backlog"></a>

**Síntoma:** `chronos_queue_lagging == 1` para una cola durante 10m.

**Diagnóstico:**

```bash
python3 - <<'PY'
import json
s=json.load(open('runtime/etl_state.json'))
for q in s['queues']:
    print(q)
PY
find runtime/queue/<cola> -maxdepth 1 -type f -printf '%TY-%Tm-%Td %TH:%TM %p\n' | sort | head
```

**Remediación:** verificar el consumidor/proceso que drena la cola, errores y
throughput. No borrar ítems sin confirmar que están procesados; si un ítem
envenenado bloquea la cola, moverlo a cuarentena con trazabilidad. Ajustar
`max_age_seconds` solo si el SLA real cambió.

## 9. Disco (`ChronosHostDiskHigh`, `ChronosHostDiskCritical`) <a name="disco"></a>

**Síntoma:** `chronos_host_disk_usage_percent > 85` (warning) o `> 93`
(critical). En este host de validación el disco estaba al 97,7% y al 100% de
capacidad, lo que impidió escribir bases de Grafana/Prometheus con volúmenes
persistentes.

**Diagnóstico:**

```bash
df -h /
df -i /
du -xhd1 / 2>/dev/null | sort -h | tail -20
docker system df
```

**Remediación:** identificar qué crece (logs, imágenes, volúmenes, datos del
proyecto). Limpiar solo lo propio y con criterio:

```bash
# Revisar antes; no ejecutar a ciegas sobre otros proyectos
docker image prune -f
docker system df
```

No borrar volúmenes de otros stacks ni hacer `docker system prune -a --volumes`
sin autorización. Si el disco está al 100%, los servicios pueden fallar con
`database or disk is full` o `Unable to create mmap-ed active query log`; liberar
espacio antes de reiniciar. Para una validación sin persistencia se puede usar
un override de tmpfs, pero no es la configuración de producción.

## 10. Memoria alta (`ChronosHostMemoryHigh`) <a name="memoria"></a>

**Síntoma:** `chronos_host_memory_usage_percent > 90` durante 10m.

**Diagnóstico:** `free -h`, `ps aux --sort=-%mem | head`, `docker stats
--no-stream`. Revisar si el crecimiento es de un contenedor del stack o de otro
proceso. **Remediación:** limitar memoria del proceso problemático, reiniciar el
servicio con causa identificada, ampliar RAM. No matar procesos ajenos sin
confirmar.

## 11. CPU alta (`ChronosHostCPUHigh`) <a name="cpu"></a>

**Síntoma:** `chronos_host_cpu_usage_percent > 90` durante 15m.

**Diagnóstico:** `uptime`, `top -b -n1 | head -20`,
`docker stats --no-stream`, revisar load average. **Remediación:** identificar
el proceso, aplicar límites o escalar; si es un job ETL, coordinar ventana.
Verificar que no sea un loop de reintentos.

## 12. Target caído (`ChronosTargetDown`, `ChronosExporterMetricsMissing`) <a name="target-down"></a>

**Síntoma:** `up{job=~"chronos-exporter|prometheus|alertmanager"} == 0` durante
2m, o falta `chronos_etl_state_valid` durante 10m.

**Diagnóstico:**

```bash
docker compose ps
docker compose logs --tail=100 exporter prometheus alertmanager
curl -v http://127.0.0.1:19100/metrics | head
curl -fsS http://127.0.0.1:19090/api/v1/targets?state=active | \
  python3 -m json.tool | head -80
```

Revisar DNS interno (`exporter`, `prometheus`, `alertmanager`), puertos,
healthcheck y errores de arranque. Si el exporter está caído, los paneles ETL
quedan sin datos y el healthcheck puede seguir escribiendo estado; no confundir
"sin datos" con "todo OK".

**Remediación:**

```bash
docker compose up -d --build exporter
# o todo el stack
docker compose up -d
```

`Prometheus` no puede alertar de su propia caída total; para eso se necesita un
watchdog externo. `ChronosExporterMetricsMissing` cubre el caso de target arriba
pero sin la métrica principal.

## 13. Configurar notificaciones reales

El receiver `noop` no envía nada. Para Slack/email/webhook:

1. Editar `alertmanager/alertmanager.yml` y agregar un receiver con el secreto
   fuera del repo (variable de entorno o archivo montado; no commitear tokens).
2. Cambiar `route.receiver` y las rutas por severidad.
3. `amtool check-config alertmanager/alertmanager.yml`.
4. Reiniciar Alertmanager: `docker compose up -d --force-recreate alertmanager`.
5. Forzar una alerta de prueba (`amtool alert add ...`) o esperar una real.

No hay credenciales en este repositorio.

## 14. Mantenimiento

- **Retención:** `PROMETHEUS_RETENTION` (default `7d`). Subirla requiere disco.
- **Imágenes:** están pinneadas (`prom/prometheus:v2.55.1`,
  `grafana/grafana:11.4.0`, `prom/alertmanager:v0.27.0`,
  `python:3.12-alpine`). Actualizar de forma controlada y volver a ejecutar
  `make test` + `make up`.
- **Grafana:** cambiar `GRAFANA_ADMIN_PASSWORD` en `.env`; el dashboard se
  reprovisiona desde JSON y no se edita desde la UI (`allowUiUpdates: false`).
- **Backup:** volúmenes `prometheus-data`, `grafana-data` y
  `alertmanager-data`; para Grafana alcanza con el JSON versionado y el
  datasource. Prometheus es telemetría, no fuente de verdad.
- **Validación:** `make test` y `./scripts/validate_prometheus.sh` después de
  tocar reglas, dashboard o config.
- **Demo:** `make demo` regenera datos sintéticos y estado; `make clean` elimina
  volúmenes del stack (no toca `runtime/`).

## 15. Checklist de cierre de incidente

- [ ] Causa raíz identificada y documentada.
- [ ] Job/cola/servicio recuperado y métrica verificada.
- [ ] Alertas resueltas (o silenciadas con expiración justificada).
- [ ] Estado ETL fresco y `/readyz` 200.
- [ ] Sin contenedores en restart loop.
- [ ] Acción preventiva creada si el SLO se agotó.
- [ ] Si cambió un SLA o umbral, actualizar config, reglas, dashboard y docs.
