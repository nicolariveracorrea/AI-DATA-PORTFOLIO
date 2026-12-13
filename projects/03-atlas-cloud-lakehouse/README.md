# ATLAS — Lakehouse cloud S3 → Glue → Redshift

Lakehouse batch de pedidos sobre AWS: aterrizaje en S3, transformaciones medallion en Glue (PySpark), catálogo con crawlers y consumo analítico en Redshift Serverless. Toda la infraestructura está definida como código con Terraform modular.

> **Estado honesto:** este entorno no tiene credenciales AWS. **No se ejecutó `terraform plan` ni `apply`**, no se creó ningún recurso y no hay outputs reales de AWS en este README. Terraform **sí** pasó `terraform fmt -check` y `terraform validate` con AWS provider `v5.100.0`; los tests locales y el pipeline puro **sí** se ejecutaron. PySpark no está instalado aquí, por lo que el test de Spark se omitió y el modo Spark del runner no se ejercitó.

## Qué demuestra

- **IaC productiva:** módulos Terraform para S3, red, IAM, Glue y Redshift Serverless, con variables, validaciones, outputs y backend local documentado.
- **Seguridad por defecto:** buckets privados con versioning, cifrado SSE-KMS (o SSE-S3 configurable), lifecycle, access logs y TLS obligatorio; Redshift en subredes privadas con SSL y auditoría.
- **Medallion real:** jobs Glue bronze/silver/gold con deduplicación, tipado, cuarentena y agregados; reglas puras testeables sin Spark.
- **Consumo SQL:** DDL idiomático, COPY desde Parquet, Spectrum sobre el catálogo, checks de calidad y reconciliación warehouse ↔ lake.
- **Honestidad operativa:** todo lo no ejecutado está marcado; no se presentan planes, ARNs ni costos reales inventados.

## Arquitectura

```text
 POS / e-commerce (JSONL)
          │
          ▼
 ┌──────────────────────────────────────────────────────────────────┐
 │ S3 raw                                                            │
 │  orders/          versioning + SSE-KMS + lifecycle + TLS-only     │
 │  _glue/scripts/   scripts de jobs                                 │
 │  _glue/tmp/       temporal (lifecycle 7 días)                     │
 │  logs en bucket aparte, Object Ownership enforced, BPA total      │
 └───────────────────────────────┬──────────────────────────────────┘
                                 │ Glue bronze (JSON → Parquet)
                                 │ + metadata de ingesta
                                 │ + JSON malformado a cuarentena
                                 ▼
 ┌──────────────────────────────────────────────────────────────────┐
 │ S3 curated                                                        │
 │  bronze/orders/       Parquet normalizado                         │
 │  silver/orders/       tipado, deduplicado, validado               │
 │  quarantine/          órdenes y motivos de rechazo                │
 │  gold/daily_sales/    agregado por fecha/categoría/moneda         │
 └───────────────┬───────────────────────────────┬──────────────────┘
                 │ Glue crawlers                 │ Glue gold
                 ▼                               ▼
       Glue Data Catalog                 (misma capa gold)
       raw / silver / gold                       │
                 │                               │
                 │                               ▼
                 │                  Redshift Spectrum (external schema)
                 │                               │
                 ▼                               ▼
 ┌──────────────────────────────────────────────────────────────────┐
 │ Redshift Serverless privado                                       │
 │  COPY silver → atlas_staging.orders                               │
 │  build → atlas_analytics.fact_orders / daily_sales                │
 │  quality → atlas_quality.check_results                            │
 │  reconciliation ↔ atlas_spectrum.daily_sales                      │
 └──────────────────────────────────────────────────────────────────┘
```

Orquestación: workflow Glue `bronze → silver → gold`, iniciado on-demand. Un trigger condicional encadena cada capa solo si la anterior termina en `SUCCEEDED`. Los crawlers quedan sin cron por defecto para evitar coste y se ejecutan manualmente (o se les pasa `crawler_schedule`).

Los wrappers resuelven `--JOB_NAME` con `getResolvedOptions`, pero **no se define como default argument en Terraform**: AWS Glue lo inyecta y lo documenta como argumento interno. Los argumentos propios (`--RAW_BUCKET`, `--CURATED_BUCKET`, `--BRONZE_PREFIX`, etc.) sí se declaran en `aws_glue_job.default_arguments`.

## Estructura

```text
03-atlas-cloud-lakehouse/
├── glue_jobs/
│   ├── atlas_core.py          # reglas puras: normalización, validación, dedupe, agregados
│   ├── local_pipeline.py      # runner puro JSONL/CSV sin Spark
│   ├── spark_pipeline.py      # implementación nativa PySpark (Glue 4 / Spark 3.3)
│   ├── bronze_job.py          # wrapper Glue
│   ├── silver_job.py
│   └── gold_job.py
├── data/raw/                  # 80 líneas sintéticas, 4 archivos, defectos intencionados
├── terraform/
│   ├── backend.tf             # local + guía de migración S3/DynamoDB
│   ├── main.tf, variables.tf, outputs.tf, locals.tf
│   ├── environments/dev.tfvars
│   └── modules/{s3,network,iam,glue,redshift}/
├── redshift/
│   ├── ddl/                   # esquemas, grupo de BI, tablas, grants
│   ├── load/                  # COPY y construcción de analytics
│   ├── spectrum/              # external schema
│   ├── quality/               # checks idempotentes por run_id
│   ├── reconciliation/        # warehouse vs lake
│   └── queries/               # consultas de consumo
├── scripts/
│   ├── generate_synthetic.py
│   └── run_local.py           # --engine auto|pure|spark
├── tests/                     # 73 tests, 1 skip condicional de Spark
├── docs/                      # arquitectura, seguridad, costos y runbook
└── Makefile
```

## Pipeline medallion

| Capa | Entrada | Transformación | Salida | Cuarentena |
|------|---------|----------------|--------|------------|
| **raw** | JSONL de pedidos | Inmutable; versionado y lifecycle | `s3://raw/orders/` | — |
| **bronze** | raw JSON | Lee con schema explícito, añade `_source_file` e `_ingest_ts`, separa JSON corrupto | Parquet en `curated/bronze/orders/`, partición `_ingest_date` | JSON malformado |
| **silver** | bronze Parquet | Trim/case, casts, dedupe por `order_id` (último `updated_at`), validación de dominio | Parquet tipado en `curated/silver/orders/` | `curated/quarantine/silver_orders/` con `_errors` |
| **gold** | silver | Filtra estados facturables, agrupa por fecha UTC, categoría y moneda | Parquet particionado en `curated/gold/daily_sales/` | — |

Reglas relevantes:

- **Deduplicación:** gana el `updated_at` más reciente; un timestamp inválido pierde frente a uno válido. Los `order_id` ausentes no se colapsan entre sí: cada fila inválida se conserva para diagnóstico.
- **Tipado:** `quantity` entero; `unit_price` decimal; timestamps ISO-8601 UTC; moneda ISO; estados y categorías contra listas cerradas.
- **Cuarentena:** motivos estables (`quantity_out_of_range`, `order_ts_future`, `invalid_json`, etc.) que se cargan en Redshift para operación.
- **Agregados:** solo `paid`, `shipped` y `delivered`; pedidos distintos por `order_id`; importes en **céntimos enteros** y ticket medio redondeado una sola vez. Evita `float` para dinero.
- **Idempotencia local:** hash SHA-256 canónico del bundle; el dataset sintético produce siempre el mismo hash.
- **Glue:** los jobs escriben con `overwrite` y los bookmarks están deshabilitados explícitamente. Es un **full refresh batch**, no un pipeline incremental; ver “Límites”.

## Modelo de datos

### Contrato raw (JSON Lines)

```json
{"order_id":"ORD-100001","customer_id":"CUST-0001","order_ts":"2026-12-01T10:15:00Z","status":"paid","product_id":"PROD-1001","category":"electronics","quantity":"2","unit_price":"129.99","currency":"USD","channel":"web","updated_at":"2026-12-01T10:16:00Z"}
```

### Silver y staging Redshift

`order_id`, `customer_id`, `order_ts`, `status`, `product_id`, `category`, `quantity`, `unit_price`, `currency`, `channel`, `updated_at`, `_source_file`, `_ingest_ts`, `_silver_ts`.

`atlas_staging.orders` replica exactamente ese esquema **en el mismo orden**: COPY desde Parquet inserta por posición y exige el mismo número de columnas. `atlas_staging.quarantine_orders` guarda los valores originales como texto y `_errors`, también en el orden del Parquet de cuarentena.

### Consumo

- `atlas_analytics.fact_orders`: una fila por pedido facturable, `DISTKEY(customer_id)`, `SORTKEY(order_date, order_ts)`.
- `atlas_analytics.daily_sales`: agregado pequeño, `DISTSTYLE ALL`, `SORTKEY(order_date)`.
- `atlas_quality.check_results`: 14 checks con estado `PASS/WARN/FAIL`, idempotentes por `run_id`.
- `atlas_quality.reconciliation_results`: comparación por fecha/categoría/moneda con tolerancia de 0.01.
- `atlas_spectrum.daily_sales`: external table sobre el catálogo Glue gold.

## Terraform

Provider AWS `~> 5.80` (resuelto a `v5.100.0`), Terraform `1.9.8` en la validación.

| Módulo | Recursos principales | Decisión |
|--------|----------------------|----------|
| `s3` | 3 buckets (raw, curated, logs), KMS opcional, versioning, lifecycle, BPA, TLS policy, access logging | Raw con retención 365 d; curated sin expiración; logs 90 d |
| `network` | VPC, 3 subredes privadas en 3 AZ, route table, S3 gateway endpoint, SG de Redshift | Sin NAT/IGW: solo S3 vía endpoint privado |
| `iam` | 3 roles y 3 policies: Glue job, Glue crawler, Redshift | Permisos por prefijo de bucket, catálogo y KMS; sin `Action:*` |
| `glue` | 3 databases, 3 crawlers, 3 jobs, security configuration, workflow y triggers | Crawlers separados; rol de job sin escritura de catálogo |
| `redshift` | Namespace + workgroup Serverless privado | `manage_admin_password`, SSL obligatorio, auditoría, VPC routing |

### Backend

`terraform/backend.tf` usa **backend local** (`terraform/terraform.tfstate`, ignorado por git) para que la demo funcione sin una cuenta. En un entorno real se debe migrar a S3 + DynamoDB para cifrado, versionado y locking; el bloque de ejemplo está comentado en ese archivo. El state local no está cifrado y puede contener metadatos de recursos: no usarlo en equipo.

### Variables y outputs

- `environments/dev.tfvars` fija entorno, región, retención, workers y capacidades.
- La contraseña de Redshift no se pasa por variable: `manage_admin_password = true` y AWS la guarda en Secrets Manager. El output `redshift_admin_secret_arn` expone solo el ARN.
- Salidas útiles: buckets, ARNs de roles, nombres de jobs/crawlers/workflow, endpoint/puerto, URI de COPY y base Glue para Spectrum.
- No hay outputs de una ejecución real: son valores definidos en HCL que Terraform resolvería al aplicar.

### Validación ejecutada

```bash
TF=/tmp/opencode/terraform make fmt-check
TF=/tmp/opencode/terraform make validate
# ...
# Success! The configuration is valid.
```

`terraform validate` comprueba tipos y esquema del provider, **no** valida cuotas, permisos efectivos, disponibilidad de 3 AZ ni que IAM permita el flujo end-to-end. Eso requiere credenciales y `plan/apply`, que no se ejecutaron.

## Seguridad

Controles implementados en el código:

- **S3:** Block Public Access en las cuatro opciones, Object Ownership `BucketOwnerEnforced`, TLS obligatorio por bucket policy, versioning, SSE-KMS con bucket key (o SSE-S3 si `create_kms_key=false`) en raw/curated, access logs a un bucket dedicado con SSE-S3 (S3 no admite SSE-KMS en el destino de server access logs) y lifecycle con expiración de no-current versions.
- **KMS:** CMK propia por defecto, rotación habilitada, ventana de borrado de 7 días. Las policies IAM solo permiten las operaciones KMS necesarias para S3 y con condición `kms:ViaService`.
- **IAM:** tres roles de mínimo privilegio. Jobs leen `raw/orders` y artefacts, escriben solo prefijos curated/temp; crawler solo lee targets y gestiona tablas de sus tres bases; Redshift solo lee silver/gold/quarantine y el catálogo silver/gold. Sin wildcards de acciones ni recursos. La trust policy de Redshift incluye `redshift.amazonaws.com` y `redshift-serverless.amazonaws.com`, como exige Serverless.
- **Red:** Redshift en subredes privadas, sin IP pública, SG con entrada 5439 solo desde el CIDR de la VPC. Gateway endpoint de S3 restringido a los buckets ATLAS. No hay NAT ni Internet Gateway.
- **Redshift:** `require_ssl`, enhanced VPC routing, audit logs (`connectionlog`, `useractivitylog`), contraseña administrada por AWS, base privada. Grupo `atlas_analyst` de solo lectura sobre analytics; `staging` y `quality` no se exponen.
- **Datos:** pedidos sintéticos pseudónimos, sin PII real. La cuarentena evita descartar silenciosamente filas malas; los importes no usan floats.
- **Secretos:** no hay credenciales, claves ni `.env` en el repo. La conexión con psql se documenta con `PGPASSWORD` en entorno, no en línea de comandos.

Riesgos residuales y mejoras pendientes: state local sin cifrar, sin Lake Formation/row-level security/masking, sin Object Lock, sin VPC Flow Logs, scripts Glue sin firma, trust policies sin condiciones de `SourceAccount`, y SQL no ejecutado contra Redshift. Ver `docs/security.md`.

## Costos (estimación, no factura)

Precios de lista de referencia en `us-east-1`; AWS cambia precios y el consumo real depende de requests, compresión y horas activas. **No hay factura real ni Cost Explorer ejecutado.**

| Concepto | Supuesto | Estimación mensual |
|----------|----------|--------------------|
| S3 Standard/IA/Glacier + requests | 100 GB, lifecycle agresivo | USD 3–8 |
| KMS CMK | 1 clave | USD 1 |
| Glue jobs | 3 jobs × 2 DPU × 10 min/día × 30 = 30 DPU-h × USD 0.44 | USD 13.20 |
| Glue crawlers | 3 × 2 DPU × 5 min/día × 30 = 15 DPU-h × USD 0.44 | USD 6.60 |
| Redshift Serverless | 8 RPU × 30 min activos/día × 30 × USD 0.375/RPU-h | USD 45 |
| Redshift storage | 50 GB × USD 0.024/GB-mes | USD 1.20 |
| CloudWatch Logs | ~1 GB ingerido + retención 14/90 d | USD 1–3 |
| **Escenario demo** | ~30 min/día de consulta, 10 min/día de Glue | **≈ USD 70/mes** |
| **Escenario 2 h/día** | 2 h/día de Redshift y 30 min/día de Glue | **≈ USD 230/mes** |

Sin actividad de consulta, el mayor costo fijo son S3/KMS/logs (aprox. USD 4–8/mes). Controles: capacidad base 8 y techo 32, sin NAT, workflow on-demand, crawlers sin schedule, lifecycle, logs con retención y opción SSE-S3 para evitar CMK. Detalle y fórmulas en `docs/cost-model.md`. Se recomienda añadir un AWS Budget con alerta antes de un apply real; no se creó porque un budget de cuenta completa sería engañoso en esta demo.

## Ejecución local

```bash
make venv                 # instala pytest en .venv
make test                 # reglas puras, pipeline, contratos Terraform/SQL
make local-demo           # pipeline puro sin Spark/AWS
make fmt-check            # requiere terraform en PATH
make validate             # init -backend=false + validate
```

También se puede usar el runner directamente:

```bash
python3 scripts/run_local.py --engine pure \
  --input data/raw --output .local/atlas --clean --run-id local-demo

# Si PySpark + Java están instalados:
python3 scripts/run_local.py --engine spark \
  --input data/raw --output .local/spark --clean
```

`--engine auto` usa Spark solo si `pyspark` y `java` existen; en este entorno eligió `pure`. La salida pura es JSONL/CSV, no Parquet, y está marcada como tal. El test de Spark se salta si falta PySpark o Java.

### Evidencia local real

Extracto del JSON que imprime `make -s local-demo` (no se reformatearon valores):

```json
{
  "run_id": "local-demo",
  "stats": {
    "input_rows": 80,
    "parsed_rows": 79,
    "malformed_json_rows": 1,
    "duplicate_rows_removed": 9,
    "valid_orders": 62,
    "quarantined_rows": 9,
    "gold_rows": 18,
    "billable_orders": 45,
    "units_sold": 151,
    "gross_revenue_cents": 3565241
  },
  "quality": {
    "status": "WARN",
    "passed": 5,
    "warned": 1,
    "failed": 0
  },
  "dataset_sha256": "ad425a6676757d8e6837ac782a8375e008f590ed6762b2061f793a505d237927"
}
```

El WARN es la ratio de cuarentena (11,25 %, por encima del umbral operativo 10 %), esperada porque el dataset incluye defectos a propósito. Los cinco checks de corrección pasan. No se ocultó el WARN ni se rebajó el umbral.

## Pruebas

```text
$ /tmp/opencode/atlas-venv/bin/python -m pytest -ra
72 passed, 1 skipped
SKIPPED [1] tests/test_spark_pipeline.py:9: could not import 'pyspark': No module named 'pyspark'
```

Cobertura de tests:

- `test_atlas_core.py`: normalización, timestamps, dinero en céntimos, 18 reglas de validación, dedupe/tie-breaking, cuarentena, agregados y checks.
- `test_local_pipeline.py`: dataset comprometido, conteos exactos, hash reproducible, outputs y `clean`.
- `test_terraform_contract.py`: módulos, backend, BPA, versioning, lifecycle, cifrado, Redshift privado/SSL, IAM acotado, Glue jobs/crawlers/workflow, ausencia de secretos y ARNs de rol hardcodeados.
- `test_sql_contract.py`: DDL, COPY con variables, Spectrum, checks de calidad y reconciliación.
- `test_spark_pipeline.py`: paridad de conteos contra el pipeline puro; **omitido aquí** por falta de PySpark.

Los tests de contrato son estáticos y complementan, no sustituyen, `terraform validate`, un `plan` y una ejecución real de SQL.

Verificación adicional (no incluida en el Makefile): se ejecutó `sqlfluff 4.6.0 parse --dialect redshift` sobre los 10 archivos SQL, tras retirar los meta-comandos de psql, sin secciones `unparsable`. Es un chequeo sintáctico estático; no valida semántica, permisos, COPY ni Spectrum en una cuenta real.

## Despliegue AWS (documentado, no ejecutado)

```bash
# Requiere credenciales AWS, permisos y una región con 3 AZ.
terraform -chdir=terraform init
terraform -chdir=terraform plan  -var-file=environments/dev.tfvars -out=atlas.tfplan
terraform -chdir=terraform apply atlas.tfplan
```

Después:

1. Subir `data/raw/*.jsonl` a `s3://<raw-bucket>/orders/`.
2. Iniciar el workflow Glue (`aws glue start-workflow-run --name ...`) o los jobs en orden.
3. Ejecutar los crawlers raw/silver/gold.
4. Conectar con `psql` al endpoint privado (VPN/bastion) y ejecutar `redshift/ddl`, `load`, `spectrum`, `quality` y `reconciliation`.
5. Cargar credenciales con `aws redshift-serverless get-credentials` o Secrets Manager; nunca pegarlas en el repositorio.

El procedimiento detallado, comprobaciones y troubleshooting están en `docs/runbook.md` y `redshift/README.md`. **Ninguno de estos pasos se ejecutó en este entorno.**

## Decisiones de diseño

1. **Redshift Serverless sobre cluster:** elimina la gestión de nodos y permite capacidad base mínima para una demo. El techo `max_capacity=32` limita el gasto. Un workload estable y predecible puede preferir un cluster provisionado con Reserved Nodes.
2. **S3 raw + curated separados:** raw es la fuente versionada e inmutable; curated contiene derivados reconstruibles. El lifecycle y la retención son distintos.
3. **SSE-KMS por defecto, SSE-S3 opcional:** demuestra cifrado con CMK, rotación y bucket keys, manteniendo una vía de bajo costo para demos.
4. **Tres roles IAM:** separar job, crawler y Redshift reduce el impacto de un script comprometido y evita que el job escriba catálogo o que el crawler lea staging.
5. **Red privada sin NAT:** Redshift solo necesita S3 para COPY/Spectrum; un gateway endpoint evita el costo y la superficie de un NAT. El acceso SQL llega desde la VPC (VPN/bastion), no desde Internet.
6. **Full refresh, no incremental:** los jobs sobrescriben capas y los bookmarks están deshabilitados de forma explícita. Para producción se debe implementar partición incremental, bookmarks con `GlueContext` o MERGE en Redshift; el README no lo presenta como resuelto.
7. **Céntimos enteros y UTC:** evita errores de redondeo y ambigüedad horaria; el contrato Spark usa UTC.
8. **Cuarentena explícita:** un pipeline batch debe poder explicar qué descartó. La cuarentena se carga y se monitorea, no se ignora.
9. **SQL parametrizado con psql:** `IAM_ROLE` y URIs se pasan como variables, no se hardcodean ARNs ni cuentas. COPY desde Parquet no usa lista de columnas: el contrato exige el mismo número y orden de columnas.
10. **Backend local en la demo:** reproducible sin infraestructura, con migración a S3/DynamoDB documentada y advertencia de no usarlo en equipo.

## Límites conocidos

- **AWS no ejecutado:** no hay `plan`, `apply`, jobs Glue, crawlers, COPY, Spectrum ni consultas Redshift reales. No se deben citar outputs AWS de este repo como evidencia de ejecución.
- **PySpark no ejecutado:** `spark_pipeline.py` está escrito para Glue 4 (Spark 3.3) y se prueba con un test que se omite sin PySpark/Java. El runner puro sí se ejecutó.
- **SQL no ejecutado:** no hubo Redshift disponible. Los tests SQL son contractuales; `psql`/COPY/Spectrum requieren validación en una cuenta.
- **Batch completo:** no hay streaming, CDC, MERGE ni backfill incremental; el workflow es on-demand y full refresh.
- **Gobierno parcial:** sin Lake Formation, RLS, masking, Object Lock, VPC Flow Logs ni firma de scripts.
- **Costos estimados:** precios de lista y supuestos, no una factura. Falta un Budget real con alcance de proyecto.
- **Región:** Redshift Serverless exige al menos 3 AZ; el módulo toma las 3 primeras disponibles. Regiones con menos AZ fallarían en plan/apply.

## Documentación

- [`docs/architecture.md`](docs/architecture.md) — componentes, flujo, contratos e idempotencia.
- [`docs/security.md`](docs/security.md) — modelo de amenazas, controles y riesgos residuales.
- [`docs/cost-model.md`](docs/cost-model.md) — supuestos, fórmulas y escenarios.
- [`docs/runbook.md`](docs/runbook.md) — despliegue, carga, operación y teardown.
- [`redshift/README.md`](redshift/README.md) — orden de ejecución SQL y variables.
- [`terraform/README.md`](terraform/README.md) — módulos, backend y comandos.

## Licencia

MIT, como el resto del portafolio.
