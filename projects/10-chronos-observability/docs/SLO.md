# CHRONOS — SLIs, SLOs y error budget

Documento operativo de los objetivos de nivel de servicio del stack CHRONOS.
Las consultas están pensadas para Prometheus 2.55+ y usan las métricas y reglas
de este proyecto. El stack retiene **7 días** por defecto
(`PROMETHEUS_RETENTION`), por lo que las ventanas de SLO también son de 7 días.
Para SLOs de 30 días hay que elevar la retención y el almacenamiento.

## 1. SLIs

### 1.1 Frescura ETL (SLI principal)

Para cada `etl_job`, una muestra de 1 minuto es "buena" si la frescura está
dentro del SLA configurado:

```promql
# SLI instantáneo por job: 1 = dentro del SLA, 0 = fuera
chronos_etl_freshness_seconds <= bool on(etl_job) chronos_etl_freshness_sla_seconds

# SLI de 1h usado por el dashboard y la alerta SLO
etl_job:chronos_etl_fresh_ratio_1h
```

La frescura se recalcula en cada scrape como
`time() - chronos_etl_last_success_timestamp_seconds`; no se confía en un valor
precalculado por el healthcheck. Un job sin éxito tiene timestamp 0 y frescura
enorme, por lo que incumple el SLI (además de disparar `NeverSucceeded`).

### 1.2 Disponibilidad del monitoreo

```promql
# Ratio de targets UP de la pila, 5m (regla grabada)
slo:chronos_monitoring_stack_up:ratio_5m

# Ratio del exporter, 5m
slo:chronos_exporter_up:ratio_5m
```

Los targets evaluados son `chronos-exporter`, `prometheus` y `alertmanager`.
Si Prometheus está caído no puede autoevaluarse; esa caída se detecta desde
fuera (watchdog externo) o por ausencia de datos.

### 1.3 Frescura del healthcheck

```promql
# 1 = estado con <= 5 minutos, 0 = estado viejo
(time() - chronos_healthcheck_last_run_timestamp_seconds) <= bool 300
```

Si el exporter o el cron fallan, este SLI cae y `ChronosETLStateStale` avisa.

### 1.4 Colas sin backlog

```promql
# 1 = cola dentro de su umbral, 0 = backlog
chronos_queue_lagging == bool 0
```

## 2. SLOs

| SLO | SLI | Objetivo | Ventana | Consecuencia |
|---|---|---|---|---|
| Frescura jobs críticos | 1.1 filtrado por `chronos_etl_job_critical=1` | **99,0%** | 7d | Alertas critical; reportes aguas abajo en riesgo |
| Frescura jobs no críticos | 1.1 filtrado por `chronos_etl_job_critical=0` | **95,0%** | 7d | Warning; se puede recuperar en la siguiente ventana |
| Disponibilidad del monitoreo | 1.2 | **99,5%** | 7d | Sin observabilidad no hay confianza en el resto |
| Healthcheck fresco | 1.3 | **99,5%** | 7d | Paneles ETL potencialmente obsoletos |
| Colas sin backlog | 1.4 por cola | **99,0%** | 7d | Backlog operativo; warning |

### Cálculo del SLI de frescura en 7 días

```promql
avg by (etl_job) (
  avg_over_time(
    (chronos_etl_freshness_seconds <= bool on(etl_job) chronos_etl_freshness_sla_seconds)
    [7d:5m]
  )
)
```

Para separar críticos de no críticos, usar el valor por job y la etiqueta
`etl_job:chronos_etl_job_critical:max`:

```promql
# Ratio por job (7d) con su criticidad
avg by (etl_job) (
  avg_over_time(
    (chronos_etl_freshness_seconds <= bool on(etl_job) chronos_etl_freshness_sla_seconds)
    [7d:5m]
  )
)
* on(etl_job)
etl_job:chronos_etl_job_critical:max
```

El resultado 1/0 es el ratio para jobs críticos/no críticos; combinarlo en un
panel o calcular el promedio por grupo en una consulta programada.

### Disponibilidad en 7 días

```promql
# Ratio global de targets de la pila
avg(avg_over_time(up{job=~"chronos-exporter|prometheus|alertmanager"}[7d]))
```

## 3. Error budget

Ventana de 7 días = **10.080 minutos**.

| Objetivo | Presupuesto de error | Minutos permitidos |
|---|---|---|
| 99,0% | 1,0% | 100,8 min |
| 99,5% | 0,5% | 50,4 min |
| 95,0% | 5,0% | 504 min |

Ejemplo: un job crítico con SLA de 30 min y SLO 99% puede estar stale hasta
~100 minutos en la semana sin agotar el presupuesto. No es una invitación a
ignorar alertas: el presupuesto se consume también por fallos parciales y por
datos ausentes.

### Política de consumo

- **< 50% del budget consumido:** operación normal; investigar warnings sin
  urgencia.
- **50–80%:** revisar causas recurrentes, priorizar fixes y reducir ruido.
- **> 80%:** congelar cambios no críticos del pipeline ETL hasta recuperar el
  margen; el owner del job debe dar un plan.
- **100%:** incidente de SLO; abrir postmortem con acciones y fecha. Las
  ventanas móviles pueden recuperar el objetivo, pero el incumplimiento queda
  registrado.

No hay presupuesto para datos ausentes: si el exporter o el healthcheck no
están disponibles, el SLO de monitoreo se consume y las decisiones sobre ETL
pierden confianza.

## 4. Burn rate y alertas

La alerta rápida actual usa el ratio de 1 hora:

```promql
etl_job:chronos_etl_fresh_ratio_1h < 0.95   # for: 15m
```

Un burn rate de 1 consume el budget en la ventana completa; 14,4x lo consume en
~5 horas (para SLO 99%). Para una implementación multi-ventana, agregar reglas
con ventanas de 5m/1h y 6h/3d:

```promql
# Fast burn (ejemplo): ratio 5m muy bajo y ratio 1h bajo
(avg_over_time((chronos_etl_freshness_seconds <= bool on(etl_job) chronos_etl_freshness_sla_seconds)[5m:1m]) < 0.90)
and on(etl_job)
(etl_job:chronos_etl_fresh_ratio_1h < 0.95)
```

La implementación entregada prioriza claridad y bajo costo: una regla de 1h
más `ChronosETLJobStale`/`CriticalJobStale` para el síntoma inmediato. Documentar
una alerta multi-ventana sin probarla sería peor que no tenerla.

## 5. Consultas de reporting

```promql
# Jobs no saludables y críticos no saludables
chronos:etl_jobs_unhealthy:sum
chronos:etl_jobs_critical_unhealthy:sum

# Peor frescura y peor SLO
max(etl_job:chronos_etl_freshness_seconds:max) by (etl_job)
min(etl_job:chronos_etl_fresh_ratio_1h) by (etl_job)

# Fallos nuevos por job en 1h
etl_job:chronos_etl_failures:increase_1h

# Cola con mayor antigüedad y suma de profundidad
chronos:queue_oldest_item_age_seconds:max
chronos:queue_depth:sum

# Estado del healthcheck
time() - chronos_healthcheck_last_run_timestamp_seconds

# Targets caídos
up{job=~"chronos-exporter|prometheus|alertmanager"} == 0
```

## 6. Exclusiones y calidad del dato

- **Mantenimientos planificados:** no hay ventanas de exclusión automáticas; si
  se para un job a propósito, marcarlo en el calendario y ajustar el SLO o la
  alerta temporalmente.
- **Datos ausentes:** si no hay muestras (exporter caído, Prometheus caído), el
  ratio calculado con `avg_over_time` puede parecer bueno. Por eso el SLO de
  monitoreo es independiente y `ChronosETLStateStale` cubre el healthcheck.
- **Retención:** 7 días por defecto. Consultas de 30 días requieren
  `PROMETHEUS_RETENTION=30d` y capacidad de disco.
- **Relojes:** frescura y timestamps dependen de la sincronización NTP del host
  y del runner ETL. Un skew mayor al SLA invalida el SLI.
- **Jobs nuevos:** hasta que exista una muestra de éxito, el job incumple el
  SLI por diseño; usar `ChronosETLJobNeverSucceeded` para detectarlo.

## 7. Revisión

- Revisión semanal: burn rate, top jobs por fallos, colas con backlog.
- Revisión mensual: objetivos, umbrales, ruido de alertas y costo de retención.
- Cualquier cambio de SLA debe actualizar `config/etl_jobs.json`, el dashboard,
  las alertas y este documento en el mismo cambio.
