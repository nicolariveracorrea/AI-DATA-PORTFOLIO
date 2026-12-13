# CHRONOS — observabilidad de servidores, aplicaciones y ETL

Stack local de monitoreo para hosts, jobs ETL y colas. Combina **Prometheus**,
**Grafana**, **Alertmanager**, un **exporter propio en Python** (solo stdlib) y un
**healthcheck en Bash** que genera el estado que consume el exporter.

El objetivo es demostrar operación real: SLIs/SLOs, reglas de grabación,
alertas accionables, dashboards provisionados como código y un runbook, no solo
una captura de pantalla.

> **Alcance honesto:** este proyecto se ejecutó localmente con datos sintéticos.
> El detalle de qué se ejecutó y qué no está en [Estado real de ejecución](#estado-real-de-ejecución).
> La entrega de notificaciones externas (Slack/email/webhook) no está configurada:
> Alertmanager usa un receiver `noop` para que las alertas queden visibles en su UI
> sin requerir credenciales.

## Puertos

Todos los puertos se publican en `127.0.0.1` por defecto y usan números no
estándar para no chocar con otros stacks:

| Servicio | URL local | Puerto host → contenedor |
|---|---|---|
| Prometheus | http://localhost:19090 | 19090 → 9090 |
| Grafana | http://localhost:13000 | 13000 → 3000 |
| Alertmanager | http://localhost:19093 | 19093 → 9093 |
| Exporter | http://localhost:19100/metrics | 19100 → 19100 |

Para exponerlo en la LAN (no recomendado sin autenticación/red privada) se puede
cambiar `CHRONOS_BIND_ADDRESS=0.0.0.0` en `.env`.

## Arquitectura

```text
┌────────────────────────────── host Linux ──────────────────────────────┐
│                                                                        │
│  config/etl_jobs.json                                                  │
│  runtime/jobs/*.json ──┐                                               │
│  runtime/sources/* ────┤                                               │
│  runtime/queue/* ──────┤                                               │
│                        ▼                                               │
│          scripts/etl_healthcheck.sh (cron o manual)                    │
│            ├── valida frescura / SLA / fuentes / colas                 │
│            ├── calcula exit code 0/1/2                                 │
│            └── escribe runtime/etl_state.json (atómico)                │
│                        │                                               │
│  /proc, / (ro)         ▼                                               │
│        └──────► exporter:19100 (Python stdlib)                          │
│                 /metrics, /healthz, /readyz                            │
│                        │                                               │
│                        ▼                                               │
│                 Prometheus:9090 ── recording + alert rules             │
│                   │             │                                      │
│                   ▼             ▼                                      │
│              Grafana:3000   Alertmanager:9093 (receiver noop)          │
│              dashboard       rutas + inhibiciones                      │
└────────────────────────────────────────────────────────────────────────┘
```

- El **healthcheck** es la única pieza que conoce la semántica de negocio ETL
  (SLA, fuentes, colas, exit code).
- El **exporter** no ejecuta ETL ni modifica archivos: solo lee `/proc`, el
  filesystem y `runtime/etl_state.json`, y expone el formato de Prometheus.
- Prometheus hace scrape cada 15 s, evalúa reglas cada 15 s y envía alertas a
  Alertmanager.
- Grafana carga automáticamente el datasource y el dashboard desde
  `grafana/provisioning/`.

## Componentes

| Ruta | Rol |
|---|---|
| `exporter/chronos_exporter.py` | Exporter HTTP sin dependencias: host, ETL, colas, self-metrics |
| `scripts/etl_healthcheck.sh` | Validación ETL/colas, escritura atómica de estado, `--dry-run` |
| `scripts/healthcheck_json.py` | Helper de parsing/render JSON y TSV (stdlib) |
| `scripts/seed_demo.sh` | Datos sintéticos reproducibles para la demo |
| `scripts/setup_tools.sh` | Descarga opcional de `promtool`/`amtool` en `.tools/` |
| `scripts/validate_prometheus.sh` | Valida config, reglas y unit tests con promtool/amtool/Docker |
| `config/etl_jobs.json` | Jobs, SLAs, fuentes y colas monitoreadas |
| `prometheus/prometheus.yml` | Scrape config |
| `prometheus/rules/recording.yml` | 13 reglas de grabación |
| `prometheus/rules/alerts.yml` | 15 alertas |
| `grafana/dashboards/chronos-overview.json` | Dashboard de 28 paneles |
| `docs/SLO.md` | SLIs, SLOs, error budget y consultas |
| `docs/RUNBOOK.md` | Diagnóstico y remediación por alerta |

## Inicio rápido

Requisitos: Docker + Docker Compose, `make`, `bash`, `python3` (3.10+; el
exporter se probó con 3.14 local y la imagen usa 3.12). Para la demo no hace
falta ninguna librería Python externa.

```bash
cd projects/10-chronos-observability

make env                 # crea .env desde .env.example
# editar .env y cambiar GRAFANA_ADMIN_PASSWORD
make demo                # genera datos sintéticos + runtime/etl_state.json
make up                  # construye el exporter y levanta el stack
make check               # prueba /healthz, /-/ready y /api/health
```

Luego abrir:

- Grafana: http://localhost:13000 → usuario `admin`, contraseña de `.env`
  → carpeta **CHRONOS** → **CHRONOS · ETL & Host Observability**.
- Prometheus: http://localhost:19090 → **Status → Targets** (3 targets UP),
  **Status → Rules** (7 grupos), **Alerts**.
- Alertmanager: http://localhost:19093 → alertas activas (receiver noop).
- Exporter: http://localhost:19100/metrics y `/readyz`.

Para bajar todo:

```bash
make down        # detiene contenedores, conserva volúmenes
make clean       # detiene y elimina volúmenes del stack
```

La demo está diseñada para mostrar salud mixta:

| Job | Estado esperado |
|---|---|
| `orders_cdc` | OK (último éxito hace 8 min, SLA 30 min) |
| `inventory_snapshot` | OK (último éxito hace 2 h, SLA 6 h) |
| `billing_reconcile` | falló y está stale (SLA 1 h, último éxito hace 3 h) |
| `marketing_export` | falló, no crítico |
| cola `orders_pending` | 3 elementos; el más viejo supera 30 min → backlog |
| cola `billing_pending` | vacía |

Por eso el healthcheck dentro de `make demo` termina con exit 2 (el target lo
informa y continúa) y Prometheus dispara alertas de job fallido/stale, backlog y
(si el disco del host supera 93%) disco crítico. Eso es intencional; el
healthcheck no oculta el estado.

## Healthcheck ETL

```bash
./scripts/etl_healthcheck.sh --help
./scripts/etl_healthcheck.sh --dry-run            # valida y muestra sin escribir
./scripts/etl_healthcheck.sh --config config/etl_jobs.json \
  --output runtime/etl_state.json
./scripts/etl_healthcheck.sh --now 1765000000     # pruebas deterministas
```

- Escribe el estado de forma atómica (`mktemp` + `mv`); un fallo no pisa el
  estado anterior.
- `--dry-run` calcula todo (incluido el render) pero no escribe ni crea el
  directorio de salida.
- No ejecuta los jobs ETL. El runner debe mantener actualizado el archivo de
  estado individual de cada job.
- Los paths de `config/etl_jobs.json` son relativos a la raíz del proyecto; los
  paths de `--config`/`--output` son relativos al directorio actual.
- Requiere `python3`, `find`, `stat`, `date` y `mktemp`.

### Exit codes

| Código | Significado |
|---|---|
| `0` | Todos los jobs/colas saludables |
| `1` | Degradación no crítica (job no crítico, cola no crítica) |
| `2` | Fallo crítico, configuración inválida o error de escritura |

### Cron

```cron
* * * * * cd /opt/chronos/10-chronos-observability && \
  ./scripts/etl_healthcheck.sh --quiet >> /var/log/chronos-healthcheck.log 2>&1
```

El cron escribe el JSON cada minuto; el exporter lo relee en cada scrape. Si el
cron deja de correr, el SLO de healthcheck y la alerta `ChronosETLStateStale`
lo detectan (estado con más de 5 min).

### Contrato del estado individual

`config/etl_jobs.json` apunta a `runtime/jobs/<job>.json`. El runner ETL debe
escribir algo como:

```json
{
  "job": "orders_cdc",
  "status": "success",
  "last_success_timestamp": 1764999520,
  "last_run_timestamp": 1764999600,
  "duration_seconds": 42.5,
  "rows_processed": 12450,
  "rows_processed_total": 5340000,
  "failures_total": 0
}
```

- `status`: `success`, `failed` o `running` (cualquier otro valor invalida el
  estado del job).
- Timestamps: epoch Unix o ISO-8601 (`Z`/`+00:00`). `last_success_timestamp`
  puede faltar o ser 0 si nunca hubo éxito.
- `rows_processed_total` y `failures_total` se exponen como counters; deben ser
  acumulados y no decrecer salvo un reset real del job.
- `source_file` es opcional en la config; si está definido, el healthcheck
  verifica existencia y, con `source_max_age_seconds > 0`, antigüedad.
- Una cola es un directorio; cada archivo regular de primer nivel es un ítem.
  `max_age_seconds` se compara contra el mtime del ítem más viejo.

## Estado agregado y métricas

`runtime/etl_state.json` (schema_version 1) contiene `generated_at`,
`generator`, `summary`, `jobs[]` y `queues[]`. El exporter valida el schema y
recalcula la frescura en cada scrape.

### Host

| Métrica | Tipo | Descripción |
|---|---|---|
| `chronos_host_cpu_usage_percent` | gauge | Delta de CPU de `/proc/stat` entre scrapes |
| `chronos_host_cpu_cores` | gauge | CPUs visibles |
| `chronos_host_load{window="1m\|5m\|15m"}` | gauge | Load average |
| `chronos_host_memory_{total,available,used}_bytes` | gauge | Memoria desde `/proc/meminfo` |
| `chronos_host_memory_usage_percent` | gauge | `(total - available) / total` |
| `chronos_host_disk_{total,available,used}_bytes{path}` | gauge | `statvfs` del filesystem configurado |
| `chronos_host_disk_usage_percent{path}` | gauge | Uso de disco |
| `chronos_host_disk_inodes_usage_percent{path}` | gauge | Uso de inodos |
| `chronos_host_uptime_seconds` | gauge | Uptime del host |
| `chronos_host_info{hostname,platform}` | gauge | Info estática |

En Docker, el exporter lee `/proc` y `/` del host mediante mounts de solo
lectura; `path` vale `/host/root`. En Docker Desktop (macOS/Windows) `/proc` y
`/` corresponden a la VM de Docker, no al host real.

### ETL

| Métrica | Tipo | Descripción |
|---|---|---|
| `chronos_etl_state_valid` | gauge | 1 si el JSON agregado es válido |
| `chronos_etl_state_age_seconds` | gauge | Antigüedad del estado |
| `chronos_etl_jobs_{total,healthy,unhealthy,critical_unhealthy,stale,failing}` | gauge | Resumen |
| `chronos_etl_job_healthy{etl_job}` | gauge | Fresco + exitoso + fuente disponible |
| `chronos_etl_job_success{etl_job}` | gauge | Último run `success` |
| `chronos_etl_job_state_valid{etl_job}` | gauge | Estado individual válido |
| `chronos_etl_job_critical{etl_job}` | gauge | Job crítico |
| `chronos_etl_last_success_timestamp_seconds{etl_job}` | gauge | 0 si nunca hubo éxito |
| `chronos_etl_last_run_timestamp_seconds{etl_job}` | gauge | Último run conocido |
| `chronos_etl_freshness_seconds{etl_job}` | gauge | `now - last_success`, recalculado en scrape |
| `chronos_etl_freshness_sla_seconds{etl_job}` | gauge | SLA configurado |
| `chronos_etl_expected_interval_seconds{etl_job}` | gauge | Cadencia esperada |
| `chronos_etl_last_run_duration_seconds{etl_job}` | gauge | Duración del último run |
| `chronos_etl_rows_processed_last_run{etl_job}` | gauge | Filas del último run |
| `chronos_etl_rows_processed_total{etl_job}` | counter | Filas acumuladas |
| `chronos_etl_failures_total{etl_job}` | counter | Fallos acumulados |
| `chronos_etl_source_file_present{etl_job}` | gauge | Fuente existe |
| `chronos_etl_source_file_age_seconds{etl_job}` | gauge | Antigüedad de la fuente |

### Colas y auto-monitoreo

| Métrica | Tipo | Descripción |
|---|---|---|
| `chronos_queue_present{queue}` | gauge | Directorio existe |
| `chronos_queue_depth{queue}` | gauge | Archivos pendientes |
| `chronos_queue_oldest_item_age_seconds{queue}` | gauge | Antigüedad del ítem más viejo |
| `chronos_queue_lagging{queue}` | gauge | 1 si supera `max_age_seconds` |
| `chronos_healthcheck_last_run_timestamp_seconds` | gauge | Última ejecución del healthcheck |
| `chronos_healthcheck_age_seconds` | gauge | Antigüedad del estado |
| `chronos_healthcheck_duration_seconds` | gauge | Duración del healthcheck |
| `chronos_healthcheck_exit_code` | gauge | Exit code 0/1/2 |
| `chronos_exporter_scrapes_total` | counter | Scrapes servidos |
| `chronos_exporter_state_errors_total` | counter | Lecturas inválidas del estado |
| `chronos_exporter_host_errors_total{collector}` | counter | Errores de recolección host |
| `chronos_exporter_build_info{version}` | gauge | Versión del exporter |

Los labels `job` e `instance` son de Prometheus; el identificador del job ETL
es **`etl_job`** para no colisionar con el label reservado `job` del scrape.

### Estados del healthcheck

`ok`, `stale`, `failed`, `running`, `stuck`, `source_missing`, `source_stale`,
`never_succeeded`, `missing`, `invalid`, `unknown`.

Solo `ok` cuenta como saludable. `running` es un run en curso dentro del
intervalo esperado; no es saludable para el SLO de frescura pero evita marcarlo
como fallido mientras avanza.

## Prometheus: grabación y alertas

Reglas de grabación principales:

- `etl_job:chronos_etl_freshness_seconds:max`
- `etl_job:chronos_etl_freshness_sla_seconds:max`
- `etl_job:chronos_etl_fresh_ratio_1h` — proporción de muestras de 1 min dentro
  del SLA en la última hora.
- `etl_job:chronos_etl_failures:increase_1h`
- `chronos:etl_jobs_unhealthy:sum`, `chronos:queues_lagging:sum`
- `slo:chronos_exporter_up:ratio_5m`,
  `slo:chronos_monitoring_stack_up:ratio_5m`

Alertas (ver `prometheus/rules/alerts.yml` y el
[runbook](docs/RUNBOOK.md)):

| Alerta | Condición | `for` | Severidad |
|---|---|---|---|
| `ChronosETLCriticalJobStale` | Frescura > SLA y job crítico | 5m | critical |
| `ChronosETLJobStale` | Frescura > SLA y job no crítico | 10m | warning |
| `ChronosETLJobFailed` | Último run no es success | 5m | warning |
| `ChronosETLJobNeverSucceeded` | Sin timestamp de éxito | 15m | warning |
| `ChronosETLHighFailureRate` | ≥3 fallos nuevos en 1 h | 5m | warning |
| `ChronosETLStateInvalid` | Estado ETL inválido/ausente | 5m | critical |
| `ChronosETLStateStale` | Healthcheck con más de 5 min | 5m | warning |
| `ChronosETLFreshnessSLOBreach` | Ratio de frescura 1 h < 95% | 15m | warning |
| `ChronosQueueBacklog` | Cola por encima de `max_age_seconds` | 10m | warning |
| `ChronosHostDiskHigh` | Disco > 85% | 10m | warning |
| `ChronosHostDiskCritical` | Disco > 93% | 5m | critical |
| `ChronosHostMemoryHigh` | Memoria > 90% | 10m | warning |
| `ChronosHostCPUHigh` | CPU > 90% | 15m | warning |
| `ChronosTargetDown` | `up == 0` en exporter/Prometheus/Alertmanager | 2m | critical |
| `ChronosExporterMetricsMissing` | `absent(chronos_etl_state_valid)` | 10m | critical |

Alertmanager define agrupación, inhibición de disco warning cuando ya hay
critical y un receiver `noop`. Para notificaciones reales, agregar un receiver
(webhook/Slack/email) en `alertmanager/alertmanager.yml` y cambiar la ruta.

## SLOs y SLIs

Resumen (detalle, consultas y error budget en [`docs/SLO.md`](docs/SLO.md)):

| SLO | Objetivo | Ventana |
|---|---|---|
| Frescura de jobs ETL críticos | 99,0% de muestras dentro del SLA | 7 días |
| Frescura de jobs ETL no críticos | 95,0% | 7 días |
| Disponibilidad del exporter/monitoreo | 99,5% de targets UP | 7 días |
| Healthcheck fresco (< 5 min) | 99,5% | 7 días |
| Colas sin backlog | 99,0% | 7 días |

## Runbook rápido

Ante una alerta:

1. Ejecutar `./scripts/etl_healthcheck.sh --dry-run` y revisar
   `runtime/etl_state.json`.
2. Confirmar el stack con `docker compose ps` y los endpoints con `make check`.
3. Revisar `docker compose logs --tail=100 exporter prometheus alertmanager`.
4. Para ETL, revisar el runner real, la fuente y la cola; el healthcheck solo
   observa. Para host, revisar `df -h /`, `free -h`, `top` y `docker stats`.
5. Verificar recuperación en Prometheus (`/alerts`) y en la UI de Alertmanager.

El detalle por alerta, con diagnóstico, remediación y checklist de cierre, está
en [`docs/RUNBOOK.md`](docs/RUNBOOK.md).

## Dashboard

`grafana/dashboards/chronos-overview.json` se provisiona automáticamente en la
carpeta **CHRONOS** (UID `chronos-overview`) con 28 paneles:

- Resumen: jobs no saludables, saludables, peor SLO de frescura, backlog máximo.
- Host: CPU, memoria, disco, load, uptime.
- ETL: salud por job, frescura vs SLA, filas, fallos, duración, último éxito,
  SLO 1 h, fallos nuevos 1 h.
- Colas: profundidad y antigüedad.
- Plataforma: targets UP/DOWN, validez del estado, edad del healthcheck,
  alertas firing.

Variables: `etl_job`, `queue`, `disk_path` (multi + All).

## Tests y validación

```bash
make test
```

Ejecuta:

1. `bash -n` de todos los scripts y `tests/test_etl_healthcheck.sh`
   (fixtures deterministas, exit codes, dry-run, colas, estado inválido).
2. 19 tests del exporter con `unittest`: endpoint HTTP, text format, labels
   escapados, schema, readiness, host, ETL, colas.
3. 9 tests de dashboard/provisioning: JSON, IDs únicos, datasource, targets,
   variables, métricas requeridas.
4. `docker compose --env-file .env.example config -q` (sintaxis/interpolación).
5. `scripts/validate_prometheus.sh`: config, 13 reglas de grabación, 15 alertas,
   15 unit tests de reglas y `amtool check-config` si hay `promtool`/`amtool`
   locales en `.tools`, en PATH o Docker accesible. Si no hay ninguno, hace
   `SKIP` explícito (no falla el pipeline por falta de herramientas).

Tools opcionales:

```bash
make tools          # descarga promtool 2.55.1 y amtool 0.27.0 en .tools/
make test-prometheus
```

## Estado real de ejecución

Verificado en este entorno (Linux, 2026-12-12):

| Comando / comprobación | Resultado |
|---|---|
| `make test` | **OK** — 83 assertions Bash + 19 tests exporter + 9 dashboard + compose config + promtool/amtool |
| `./scripts/validate_prometheus.sh` | **OK** — Prometheus 2.55.1: 13 recording + 15 alerts; 15 casos de unit test; Alertmanager 0.27.0 OK |
| `docker compose --env-file .env.example config -q` | **OK** |
| `docker compose up -d --build` (primer intento) | **No completó** por disco del host al 100% (`/dev/nvme0n1p2 49G 49G 0 100%`). Grafana: `database or disk is full`; Prometheus: panic `Unable to create mmap-ed active query log` |
| Stack completo con override temporal de tmpfs (fuera del repo) | **OK** — 4 contenedores Up, 3 targets UP, 7 grupos de reglas, dashboard provisionado, datasource health OK, 28 paneles; alertas ETL en `firing` y recibidas por Alertmanager; alertas de disco/cola/SLO evaluadas en `pending` |
| Alertas en Prometheus | **OK** — `ChronosETLCriticalJobStale` y `ChronosETLJobFailed` pasaron a `firing` y Alertmanager las recibió (receiver noop); `ChronosHostDisk*`, `ChronosQueueBacklog` y SLO quedaron `pending` dentro de su `for` |
| `docker compose up -d --build` tras liberar espacio temporal | **OK** — los 4 servicios arrancaron con volúmenes persistentes; `/ready`, `/api/health`, targets y dashboard respondieron. El disco volvió al 100% durante la prueba, por lo que se bajó el stack y se eliminaron volúmenes |
| `curl` a Prometheus/Grafana/Alertmanager/exporter | **OK** — `/ready`, `/api/health`, `/healthz`, `/readyz` y `/metrics` responden |
| Consultas PromQL de host/ETL/colas/recording | **OK** — `chronos_etl_jobs_total=4`, 2 saludables, frescura por job, CPU/mem/disco, colas y ratios SLO |
| Cron en producción | **No ejecutado** — solo se documenta la línea |
| Notificación externa | **No configurada** — receiver noop |
| Docker Desktop / cloud / ETL real | **No ejecutado** |

El host de validación tenía el disco al 100%: el primer intento con volúmenes
persistentes falló por falta de espacio. Se liberó espacio temporal, se validó
el stack con volúmenes persistentes y también con un override de tmpfs para
poder esperar las alertas sin llenar el disco. El override se usó únicamente
para validar y no forma parte del proyecto. En un host con espacio, el
`docker-compose.yml` entrega volúmenes persistentes normales. Al finalizar la
validación se ejecutó `docker compose down -v`; **no quedaron contenedores ni
volúmenes de CHRONOS**.

## Seguridad y límites

- Todos los puertos se publican en `127.0.0.1` por defecto; Prometheus,
  Alertmanager, Grafana y el exporter **no tienen autenticación propia** salvo
  el login de Grafana. No exponer directamente a Internet.
- La contraseña de Grafana se toma de `.env` (ignorado por git). No hay secretos
  commiteados; el ejemplo usa una contraseña de demo.
- El exporter corre como usuario no root, con rootfs de solo lectura, `tmpfs`
  para `/tmp` y mounts de host en solo lectura. El mount de `/` es amplio:
  ajustar `CHRONOS_HOST_ROOT` para reducir el alcance.
- El exporter limita el body de requests, no permite POST/PUT/DELETE, escapa
  labels y valida tamaño/schema del estado (máximo 2 MB).
- El healthcheck no sigue symlinks para colas (solo archivos regulares de primer
  nivel) y escribe con `umask` estándar; no se ejecuta como root en el flujo
  documentado.
- Los counters ETL provienen del estado externo; Prometheus maneja resets, pero
  la fuente de verdad es el runner ETL.
- Los datos de demo son sintéticos y no contienen PII.

## Limitaciones conocidas

- El healthcheck no ejecuta jobs ni corrige fallos; solo observa.
- La frescura se calcula con el reloj del exporter y del healthcheck; un skew
  grande (> SLA) puede producir falsos positivos.
- El dashboard y las reglas se validan estáticamente y con promtool; no hay
  tests de render visual con navegador.
- En Docker Desktop, `/proc` y `/` son de la VM, no del host físico.
- El receiver `noop` no entrega notificaciones; el valor demostrado es la
  evaluación, agrupación e inhibición de Alertmanager.

## Estructura

```text
10-chronos-observability/
├── Makefile
├── docker-compose.yml
├── .env.example
├── config/etl_jobs.json
├── exporter/
│   ├── Dockerfile
│   ├── chronos_exporter.py
│   └── tests/test_exporter.py
├── scripts/
│   ├── etl_healthcheck.sh
│   ├── healthcheck_json.py
│   ├── seed_demo.sh
│   ├── setup_tools.sh
│   └── validate_prometheus.sh
├── prometheus/
│   ├── prometheus.yml
│   ├── rules/{recording,alerts}.yml
│   └── tests/{etl,host}_rules_test.yml
├── alertmanager/alertmanager.yml
├── grafana/
│   ├── provisioning/datasources/prometheus.yml
│   ├── provisioning/dashboards/dashboards.yml
│   └── dashboards/chronos-overview.json
├── tests/
│   ├── fixtures/
│   ├── test_etl_healthcheck.sh
│   └── test_dashboard.py
├── docs/{SLO,RUNBOOK}.md
└── runtime/               # generado; ignorado por git
```

## Licencia

MIT, igual que el resto del portafolio.
