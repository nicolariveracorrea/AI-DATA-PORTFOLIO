# Redshift SQL ATLAS

DDL, carga, Spectrum, calidad y reconciliación para Redshift Serverless.

> **No se ejecutó contra Redshift.** No hay clúster/namespace ni credenciales en este entorno. Los scripts están escritos para `psql` y requieren una conexión real para validar COPY, Spectrum y tipos.

## Orden de ejecución

```text
ddl/01_schemas.sql
ddl/02_roles.sql
ddl/03_tables.sql
ddl/04_grants.sql
load/01_copy_silver.sql        ← requiere iam_role, silver_s3_uri, quarantine_s3_uri
load/02_build_analytics.sql
quality/01_quality_checks.sql  ← requiere run_id (opcional)
crawlers Glue raw/silver/gold  ← fuera de SQL
spectrum/01_external_schema.sql ← requiere iam_role, glue_database
reconciliation/01_reconcile_lake_vs_warehouse.sql ← requiere run_id
queries/01_analytics_examples.sql
```

El orden exacto y los comandos con `psql` están en `docs/runbook.md`.

## Esquemas

| Esquema | Contenido | Acceso |
|---------|-----------|--------|
| `atlas_staging` | `orders` (COPY silver), `quarantine_orders` | Admin/loader; no BI |
| `atlas_analytics` | `fact_orders`, `daily_sales` | `atlas_analyst` solo lectura |
| `atlas_quality` | `check_results`, `reconciliation_results` | Admin/operación; no BI |
| `atlas_spectrum` | External schema sobre Glue gold | `atlas_analyst` lectura |

## COPY desde S3

- `COPY` usa `IAM_ROLE :'iam_role'` y `FORMAT AS PARQUET`.
- **No se especifica lista de columnas.** COPY desde Parquet inserta por posición: las tablas tienen el mismo número de columnas y exactamente el mismo orden que el select de Spark. No se apoya en nombres.
- `TRUNCATE` + COPY es un full refresh. No es atómico entre ambas tablas; un fallo deja staging parcial. Para producción, cargar en tablas alternativas y hacer swap.
- Si el bucket usa SSE-KMS, el rol necesita `kms:Decrypt` (Terraform lo incluye con condición `kms:ViaService`).
- La cuarentena contiene strings; bronze raw malformado no se carga aquí.

Variables psql requeridas:

```text
iam_role          ARN del rol redshift (output redshift_iam_role_arn)
silver_s3_uri     s3://<curated>/silver/orders/
quarantine_s3_uri s3://<curated>/quarantine/silver_orders/
run_id            identificador del batch para checks/reconciliación
glue_database     base Glue gold (output redshift_spectrum_glue_database)
```

## Modelo analítico

- `fact_orders`: pedidos facturables (`paid`, `shipped`, `delivered`), `gross_revenue = quantity * unit_price`, `DISTKEY(customer_id)`, `SORTKEY(order_date, order_ts)`.
- `daily_sales`: agregado por fecha/categoría/moneda, ticket medio y unidades; `DISTSTYLE ALL` por tamaño pequeño.
- Los importes usan `NUMERIC`, no `FLOAT`. Las fechas se derivan de timestamps UTC.

## Calidad

`quality/01_quality_checks.sql` ejecuta 14 checks e inserta resultados idempotentes por `run_id`:

- staging no vacío, unicidad de order_id en staging y fact;
- filas facturables = filas de fact; revenue y unidades cuadran;
- cantidad/precio válidos, fechas no futuras, moneda soportada;
- cuarentena con motivos y ratio (WARN > 10 %, FAIL > 25 %);
- métricas gold no negativas.

La ratio puede dar WARN con el dataset sintético porque incluye defectos intencionados. No es un fallo de corrección.

## Spectrum

`spectrum/01_external_schema.sql` crea:

```sql
CREATE EXTERNAL SCHEMA IF NOT EXISTS atlas_spectrum
FROM DATA CATALOG
DATABASE :'glue_database'
IAM_ROLE :'iam_role';
```

Prerrequisito: crawler gold ejecutado y tabla `daily_sales` visible en la base Glue. La tabla externa incluye `order_date` como partición; si el crawler la infiere como texto, las consultas y la reconciliación castean a fecha. Verificar el esquema real con `\d atlas_spectrum.daily_sales` antes de confiar en los casts.

## Reconciliación

Compara por fecha/categoría/moneda:

- `atlas_analytics.daily_sales` (warehouse);
- `atlas_spectrum.daily_sales` (lake gold; `gross_revenue_cents / 100`).

Usa `FULL OUTER JOIN`; una fila ausente en cualquiera de los lados es `FAIL`, no se enmascara con cero. Tolerancia USD 0.01. El resultado se guarda en `atlas_quality.reconciliation_results`.

## Notas de sintaxis psql

- `\if :{?var}` comprueba que la variable exista; `\quit` corta si falta.
- `\gexec` crea el grupo `atlas_analyst` de forma idempotente consultando `pg_group`; no hay `CREATE GROUP IF NOT EXISTS` en Redshift.
- Las variables se citan (`:'iam_role'`), lo que evita inyección por concatenación. No se usan literales de cuenta/ARN en los scripts.
- `04_grants.sql` no usa `ALTER DEFAULT PRIVILEGES`; si se crean tablas nuevas, repetir el `GRANT SELECT ON ALL TABLES`.

## Pendiente de validar en una cuenta

- Sintaxis exacta de todas las sentencias contra una versión real de Redshift (no se dispone de servidor).
- Mapeo COPY Parquet ↔ tipos, especialmente timestamps y columnas con guion bajo.
- Comportamiento de `CREATE EXTERNAL SCHEMA` y permisos de Spectrum.
- Runtime de las consultas y plan de Spectrum.
- Idempotencia de `\gexec` con el catálogo `pg_group` de la versión desplegada.
