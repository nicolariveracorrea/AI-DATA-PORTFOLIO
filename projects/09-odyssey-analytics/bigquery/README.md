# ODYSSEY · BigQuery

Artefactos de producción para el destino BigQuery. **No se ejecutaron** contra
GCP: no hay proyecto, credenciales ni facturación en este entorno. La ejecución
local real se hace con DuckDB (`make build`); este directorio documenta cómo
sería el despliegue.

## Archivos

| Archivo | Propósito |
|---|---|
| `ddl.sql` | Datasets, tablas raw y marts; particiones, clustering, retención y `require_partition_filter` |
| `access_policies.sql` | Grants por dataset, row access policies por país y nota de policy tags PII |
| `scheduled_query_daily_kpi.sql` | MERGE idempotente del KPI diario por canal |
| `create_scheduled_query.sh` | Alta de la scheduled query con `bq query --schedule` |
| `costs.md` | Supuestos de precio, escenarios y controles de costo |

## Despliegue previsto

```bash
# 0) Autenticación y proyecto
gcloud auth login
gcloud config set project "$GCP_PROJECT_ID"
gcloud auth application-default login

# 1) Datasets y tablas
bq query --use_legacy_sql=false < bigquery/ddl.sql

# 2) dbt contra BigQuery (instala antes el adapter)
pip install "dbt-bigquery>=1.10,<2.0"
export DBT_TARGET=bigquery
export GCP_PROJECT_ID="mi-proyecto"
export BQ_DATASET=odyssey            # los custom schemas crean odyssey_raw, etc.
export BQ_LOCATION=US
export BQ_MAX_BYTES_BILLED=1000000000
cd odyssey && dbt build --target bigquery

# 3) Políticas (después de que existan las tablas de marts)
bq query --use_legacy_sql=false < bigquery/access_policies.sql

# 4) Scheduled query
GCP_PROJECT_ID="mi-proyecto" ./bigquery/create_scheduled_query.sh
```

El perfil `bigquery` de `odyssey/profiles.yml` usa `method: oauth` (ADC), no
claves embebidas. Para CI, cambia a `method: service-account` y referencia
`GOOGLE_APPLICATION_CREDENTIALS`; nunca versiones el JSON.

## Decisiones de modelado físico

- **`fct_ventas` particionada por `order_date`** y clusterizada por
  `customer_key, product_key`: casi todas las consultas de BI filtran por fecha
  y luego cruzan cliente/producto.
- **Marts mensuales particionados por `month_start_date`** y clusterizados por
  `channel`/`category`: permiten podar por mes y reducir bytes.
- **Raw particionado por `order_date`** con `require_partition_filter`. En
  `raw.order_lines` la fecha se desnormaliza en la ingesta porque la línea no
  trae fecha propia.
- **Retención raw de 5 años**; los marts no expiran porque son pequeños y
  alimentan histórico de BI.
- **`kpi_diario`** es un snapshot operativo append/merge por día; no sustituye
  a los marts de dbt.
- Los modelos aplican `partition_by`/`cluster_by` solo cuando
  `target.type == 'bigquery'`, para que DuckDB local siga funcionando sin
  configuración específica de BigQuery.

## Row-level security

`fct_ventas` y `dim_customers` tienen políticas por país. Consideraciones:

- Si un usuario tiene `dataViewer` pero no está cubierto por ninguna política,
  ve **0 filas**. Asigna los grupos regionales correctos.
- Owner/Admin del proyecto pueden omitir RLS según IAM; no lo uses como único
  control para datos regulados.
- El email y el nombre son PII: aplícales un policy tag de Dataplex y limita el
  acceso al dato en claro. El SQL de policy tags depende de la taxonomía y el
  proyecto; se documenta como tarea de gobierno, no se automatiza aquí.

## Scheduled query

- Corre a las **05:00** (zona por defecto del proyecto; ajústala a UTC).
- Procesa `order_date = DATE_SUB(CURRENT_DATE(), INTERVAL 1 DAY)`.
- Es idempotente: si se reintenta, el `MERGE` actualiza las filas del día en vez
  de duplicarlas.
- Límite de 1 GiB por ejecución (`--maximum_bytes_billed`).
- Si no hubo pedidos ayer, no inserta filas; el dashboard debe tolerar el hueco.

## Costos

Resumen: el dataset demo ocupa < 20 MB y cuesta céntimos. El riesgo aparece al
escalar y consultar sin filtros de partición. Revisa `costs.md` para escenarios,
consulta de `INFORMATION_SCHEMA.JOBS_BY_PROJECT` y límites.
