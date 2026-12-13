# AURORA — Lakehouse bancario sintético

Pipeline batch tipo **medallion** (bronze → silver → gold) para transacciones
bancarias sintéticas. Genera datos con defectos deliberados, los procesa con
PySpark local, escribe Parquet particionado por fecha, ejecuta SQL analítico y
deja artefactos Terraform/Glue para un despliegue AWS que **no fue ejecutado**.

> **Alcance honesto:** todo lo marcado como local se ejecutó en este entorno.
> AWS, S3, Glue, Athena y Terraform `plan/apply` no se ejecutaron por falta de
> credenciales. Terraform sí se formateó y validó localmente.

---

## 1. Arquitectura

```mermaid
flowchart LR
    GEN["Generador seeded<br/>24.000 base + 2% duplicados + 2% inválidos"]
    RAW["data/raw<br/>4 CSV"]
    BRONZE["BRONZE<br/>Parquet string + copia raw<br/>partición _ingest_date"]
    SILVER["SILVER<br/>dedupe + cast + dims + 18 reglas<br/>partición txn_date"]
    QUAR["CUARENTENA<br/>motivos en array<br/>partición quarantine_date"]
    GOLD["GOLD<br/>daily_branch_kpis<br/>customer_balance_daily<br/>merchant_risk<br/>partición por fecha"]
    SQL["SQL analítico<br/>5 consultas"]
    AWS["AWS (no ejecutado)<br/>S3 + Glue Catalog + IAM<br/>Glue job + 3 crawlers"]

    GEN --> RAW --> BRONZE --> SILVER
    SILVER -->|válidos| GOLD --> SQL
    SILVER -->|rechazados| QUAR
    AWS -.->|mismo código de transformación| SILVER
    AWS -.-> GOLD
```

### Estructura

```text
01-aurora-banking-lakehouse/
├── aurora/
│   ├── generator.py          # datos sintéticos reproducibles
│   ├── quality.py            # reglas puras (testeables sin JVM)
│   ├── transforms.py         # dedupe, validación, enrich y gold en Spark
│   ├── pipeline.py           # CLI y orquestación
│   ├── analytics.py          # vistas temporales + sql/*.sql
│   ├── spark_session.py      # SparkSession local[*]
│   └── jobs/
│       ├── bronze.py         # landing + copia raw
│       ├── silver.py         # validación + cuarentena
│       └── gold.py           # 3 tablas analíticas
├── sql/                      # 5 consultas Spark SQL/Athena-compatible
├── aws/
│   ├── glue/aurora_glue_job.py
│   └── terraform/            # S3, Glue, IAM, job, crawlers
├── tests/                    # 37 tests (34 puros + 3 con Spark)
├── scripts/                  # lint y bundle para Glue
├── docs/evidence/            # métricas reales de la ejecución
├── Dockerfile                # Python 3.11 + OpenJDK 17 + PySpark
├── Makefile
└── README.md
```

---

## 2. Modelo de datos

### Datos de entrada (`data/raw/`)

| Archivo | Filas | Contenido |
|---------|------:|-----------|
| `transactions.csv` | 24.960 | 24.000 base + 480 duplicados + 480 inválidos |
| `accounts.csv` | 1.200 | 1.000 clientes; algunas cuentas secundarias |
| `branches.csv` | 25 | US, CA, MX, CO, ES |
| `merchants.csv` | 120 | 12 categorías, 5 países |

Ventana sintética fija: **2026-08-01 → 2026-11-30**. `as_of` de calidad:
**2026-12-01**. El generador usa `seed=42` por defecto y es byte-reproducible.

`transactions.csv` contiene:
`transaction_id, account_id, merchant_id, amount, currency, direction,
event_timestamp, channel, country, status, device_id, source_system, ingested_at`.

Dimensiones:

- `accounts`: `account_id, customer_id, branch_id, account_type, currency,
  opening_balance, opened_on, status`.
- `branches`: `branch_id, branch_name, city, region, country, currency, opened_on`.
- `merchants`: `merchant_id, merchant_name, merchant_category, country`.

### Bronze

- Lee los CSV como **strings** (`inferSchema=false`) para no perder precisión ni
  descartar filas defectuosas.
- Añade `_source_file`, `_ingest_date`, `_ingested_at`.
- Escribe Parquet particionado por `_ingest_date`.
- Copia los CSV originales a `warehouse/bronze/_raw/` como evidencia inmutable.
- Tablas: `bronze/{transactions,accounts,branches,merchants}`.

### Silver

1. Deduplica por `transaction_id` con `ROW_NUMBER()` ordenando por
   `ingested_at` descendente, luego `_ingested_at` de bronze, `event_ts` y monto.
   Gana la versión más reciente (corrección tardía).
2. Castea `amount` a `DECIMAL(18,2)` y timestamps; normaliza strings.
3. Enriquece con cuentas, sucursales y merchants usando joins broadcast.
4. Aplica las reglas de calidad y separa:
   - `silver/transactions` → válidos, partición `txn_date`.
   - `silver/quarantine` → rechazados con `reasons[]`, partición
     `quarantine_date`.
5. Escribe métricas en `_metadata/silver_metrics.json`.

### Gold

| Tabla | Grano | Partición | Filas demo |
|-------|-------|-----------|-----------:|
| `daily_branch_kpis` | sucursal × día | `txn_date` | 3.046 |
| `customer_balance_daily` | cliente × moneda × día con actividad | `balance_date` | 21.584 |
| `merchant_risk` | merchant (snapshot) | `snapshot_date` | 120 |

Columnas principales:

- **daily_branch_kpis:** `txn_count, settled_count, declined_count,
  chargeback_count, refund_count, settled_amount, chargeback_amount,
  refund_amount, gross_amount, avg_ticket, active_customers, chargeback_rate`.
- **customer_balance_daily:** `txn_count, credit_amount, debit_amount,
  net_change, opening_balance, ending_balance`.
- **merchant_risk:** `txn_count, settled_amount, gross_amount, avg_ticket,
  chargeback_count, refund_count, declined_count, chargeback_rate, refund_rate,
  decline_rate, risk_score, risk_band`.

#### Semántica del balance

- `SETTLED + CREDIT` suma; `SETTLED + DEBIT` resta.
- `REFUND` suma (devolución); `CHARGEBACK` resta.
- `PENDING` y `DECLINED` no afectan el balance.
- `opening_balance` se agrega por cliente y moneda desde `accounts`.
- `ending_balance = opening_balance + suma acumulada de net_change`.

#### Score de riesgo de merchant

```text
risk_score = min(100,
    350 × chargeback_rate
  + 120 × refund_rate
  +  80 × decline_rate
  +   8 si el país es MX o CO
  +   5 si el merchant tiene < 10 transacciones
)
```

Bandas: `HIGH ≥ 30`, `MEDIUM ≥ 12`, `LOW < 12`. Es un score transparente y
demostrativo, no un modelo predictivo.

---

## 3. Calidad de datos

El generador inyecta **480 filas inválidas** (2%) y **480 duplicados** (2%).
Cada tipo de defecto aparece 40 veces con `rows=24000`.

| Regla / motivo | Qué detecta |
|----------------|-------------|
| `missing_transaction_id`, `invalid_transaction_id` | ID vacío o que no cumple `^TXN\d{10}$` |
| `missing_account_id`, `unknown_account_id` | cuenta vacía o inexistente en la dimensión |
| `missing_amount`, `invalid_amount` | monto vacío o no numérico |
| `non_positive_amount`, `amount_above_limit` | monto ≤ 0 o > 50.000 |
| `missing_event_timestamp`, `invalid_event_timestamp` | timestamp vacío o no parseable |
| `event_before_window`, `event_in_future` | fuera de 2026-08-01 → `as_of` |
| `invalid_channel`, `invalid_status` | fuera de los dominios permitidos |
| `invalid_country`, `invalid_currency`, `invalid_direction` | códigos no permitidos |
| `unknown_merchant_id` | merchant no vacío e inexistente |

Los registros rechazados **no se borran**: se escriben en cuarentena con todos
los motivos aplicables. Las reglas Spark se implementan con expresiones nativas
(sin UDF) y `aurora/quality.py` contiene el mismo contrato en Python puro para
tests rápidos.

---

## 4. SQL analítico

`sql/` contiene cinco consultas ejecutables con `make analytics`:

1. `01_branch_performance.sql` — ranking mensual de sucursales por monto liquidado.
2. `02_customer_balance_trend.sql` — mayores variaciones de balance a 7 días.
3. `03_merchant_risk_top.sql` — merchants por riesgo y chargebacks.
4. `04_quality_quarantine_breakdown.sql` — motivos de cuarentena y porcentaje.
5. `05_pipeline_row_counts.sql` — conteos end-to-end de las capas.

El stage registra vistas temporales (`silver_transactions`,
`silver_quarantine`, `gold_*`) y escribe el resultado (máx. 200 filas) en
`data/warehouse/analytics/<consulta>/`. El dialecto es Spark SQL 3.5; las
funciones usadas (`date_trunc`, `date_sub`, `ROW_NUMBER`, `DENSE_RANK`,
`explode`) también existen en Athena/Trino.

---

## 5. AWS / Glue / Terraform

`aws/terraform/` define, sin haberse aplicado:

- Bucket S3 con versionado, SSE-S3, block public access, política TLS-only,
  lifecycle a STANDARD_IA/GLACIER, abort de multipart y expiración de versiones.
- Base de datos de Glue Catalog.
- Rol IAM para Glue con permisos S3, catálogo y CloudWatch Logs acotados.
- Subida del script Glue y del bundle `dist/aurora-glue.zip`.
- Glue Job 4.0 PySpark con `--extra-py-files`, `--warehouse`, `--as_of`,
  logs continuos y concurrencia máxima 1.
- Tres crawlers para las tablas gold.

El script `aws/glue/aurora_glue_job.py` importa **el mismo**
`aurora.transforms` que el pipeline local. No hay una segunda copia de las
reglas de negocio.

```bash
make glue-bundle
cd aws/terraform
cp terraform.tfvars.example terraform.tfvars
terraform init -backend=false
terraform validate
# terraform plan/apply requieren credenciales y un bucket disponible.
```

**No ejecutado:** `terraform plan`, `terraform apply`, subida a S3, ejecución de
Glue, crawlers o consultas Athena.

---

## 6. Cómo ejecutar

### Docker (recomendado)

```bash
cd projects/01-aurora-banking-lakehouse
docker build -t aurora-lakehouse:local .
docker run --rm aurora-lakehouse:local make test
docker run --rm aurora-lakehouse:local make lint
docker run --rm aurora-lakehouse:local make demo
```

`make demo` genera 24.960 filas raw, ejecuta bronze/silver/gold y las cinco
consultas SQL. El resultado queda en `data/` (ignorado por Git).

El Dockerfile fija `python:3.11-slim-bookworm` (no `slim` a secas) porque el tag
móvil pasó a Debian trixie, que ya no ofrece OpenJDK 17. Incluye Python 3.11,
OpenJDK 17 headless y PySpark 3.5.3; el worker corre como usuario no-root.

### Local

Requisitos: Python 3.10+ (probado con 3.11), Java 17 y `make`.

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
export JAVA_HOME=/usr/lib/jvm/java-17-openjdk-amd64
make demo
```

### CLI

```bash
# Pipeline completo; genera datos si faltan
python -m aurora.pipeline --input data/raw --warehouse data/warehouse

# Stages separados
python -m aurora.pipeline --stage generate --rows 24000 --seed 42
python -m aurora.pipeline --stage bronze --input data/raw --warehouse data/warehouse
python -m aurora.pipeline --stage silver --warehouse data/warehouse
python -m aurora.pipeline --stage gold   --warehouse data/warehouse
python -m aurora.pipeline --stage sql    --warehouse data/warehouse

# Regenerar y limpiar el warehouse
python -m aurora.pipeline --stage all --regenerate --clean
```

Opciones útiles: `--rows`, `--seed`, `--as-of YYYY-MM-DD`, `--ingest-date`,
`--master 'local[2]'`. El warehouse y el input son configurables; no hay rutas
hardcodeadas en los jobs.

### Tests y lint

```bash
make test     # 37 tests: generador, reglas puras, Spark, end-to-end
make lint     # compileall + Ruff + bash -n + SQL no vacío
```

`make lint` valida Terraform solo si `terraform` está en el PATH; en este
entorno se ejecutó aparte con Terraform 1.9.8.

---

## 7. Evidencias reales

Ejecutado el **2026-12-12** en Docker
(`python:3.11-slim-bookworm`, Python 3.11.18, OpenJDK 17.0.21.1, PySpark 3.5.3).

| Comando | Resultado exacto |
|---------|------------------|
| `docker build -t aurora-lakehouse:local .` | OK; imagen 1,23 GB |
| `docker run --rm ... make lint` | `All checks passed!`; `21 files already formatted`; `[lint] OK` |
| `docker run --rm ... make test` | `37 passed in 53.50s` |
| `make demo` (`--rows 24000 --seed 42`) | 24.960 raw → 24.000 válidos, 480 cuarentena, 480 duplicados; 58,95 s |
| `terraform fmt -check -recursive` | sin diferencias |
| `terraform init -backend=false` + `validate` | AWS provider 5.100.0; `Success! The configuration is valid.` |

Métricas de la demo:

```text
Bronze:  transactions 24.960 | accounts 1.200 | branches 25 | merchants 120
Silver:  raw 24.960 | deduplicado 24.480 | válidos 24.000
         cuarentena 480 (1,9231%) | duplicados eliminados 480
         12 motivos × 40 filas
Gold:    daily_branch_kpis 3.046
         customer_balance_daily 21.584
         merchant_risk 120 (snapshot 2026-11-30)
SQL:     40 / 20 / 20 / 12 / 5 filas
```

Evidencia versionada en `docs/evidence/`:
`run_summary.json`, `silver_metrics.json`, `gold_metrics.json`,
`pipeline_row_counts.csv`, `quarantine_breakdown.csv`.

> Nota de entorno: el daemon Docker de este host tenía el filesystem raíz lleno;
> la demo se ejecutó montando `data/` desde `/home` y un `tmpfs` con `exec` para
> `/tmp` (Snappy necesita mmap ejecutable). Los comandos del README son los
> estándar y no requieren ese workaround en un host con espacio normal.

---

## 8. Decisiones de diseño

- **Parquet + particiones por fecha** en todas las capas; bronze particiona por
  lote de ingesta y silver/gold por fecha de negocio.
- **Deduplicación determinista** por `transaction_id`, conservando la versión
  con mayor `ingested_at`; después se valida, de modo que una corrección tardía
  inválida también cae en cuarentena.
- **Cuarentena en vez de descarte**: los rechazos son consultables y explican el
  motivo con un array.
- **Bronze sin tipado**: conserva strings y una copia CSV para auditoría.
- **Reglas nativas de Spark** (sin UDF Python) y un espejo puro en
  `quality.py` para tests unitarios.
- **Dimensiones pequeñas con broadcast**; datos de 25k filas para que la demo
  corra en un contenedor sin tuning.
- **Fechas fijas y `as_of` explícito** para reproducibilidad; no se depende del
  reloj para validar eventos.
- **Batch full-refresh**: cada corrida sobrescribe las tablas. No se implementa
  CDC, streaming ni SCD2; el escenario lo justifica y se declara como límite.
- **Un solo código de transformación** para local y Glue vía bundle
  `--extra-py-files`.
- **Compatibilidad Glue 4.0/Python 3.10**: se evitan APIs exclusivas de Python
  3.11 aunque la imagen local use 3.11.
- **Terraform con bucket name derivado** de cuenta/región si no se informa, para
  evitar colisiones; `force_destroy=false` por defecto.

---

## 9. Límites y lo que no se ejecutó

- **Hadoop/HDFS:** no se usó un clúster. Spark corrió en `local[*]` sobre
  `file://`; las librerías Hadoop vienen con PySpark pero no se levantó HDFS,
  YARN ni un metastore Hive.
- **AWS real:** S3, Glue, Athena, IAM y crawlers no se desplegaron. Terraform
  solo pasó `fmt` y `validate`; no hubo `plan`/`apply` ni credenciales.
- **Glue:** el script no se ejecutó en AWS. Se validó sintácticamente
  (`compileall`/Ruff) y reutiliza transformaciones cubiertas por tests locales.
- **Incremental:** no hay ingesta incremental, CDC, late-data handling
  productivo ni SCD2. Es un batch full-refresh.
- **Escala:** 24k transacciones no son un benchmark; el particionado y broadcast
  están pensados para demostrar el diseño, no para medir rendimiento a escala.
- **Datos:** 100% sintéticos; no hay PII. El score de riesgo es una fórmula
  explicable con fines de portfolio, no un modelo validado.
- **Power BI/BI:** no se incluye dashboard; el consumo es SQL/CSV.

---

## 10. Limpieza

```bash
make clean          # borra data/warehouse y dist/
rm -f data/raw/*.csv data/raw/_generation_summary.json
```

Los datos se regeneran con `make generate` o `make demo`. Los tests no dependen
de los artefactos de la demo: generan sus propios datos temporales.
