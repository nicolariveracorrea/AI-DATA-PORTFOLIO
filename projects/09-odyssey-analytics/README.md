# ODYSSEY · Inteligencia de negocio con dbt, BigQuery y Power BI

Plataforma analítica de e-commerce que transforma datos crudos de clientes,
productos, pedidos y líneas en un modelo estrella listo para BI. La demo se
ejecuta de verdad con **dbt + DuckDB**; BigQuery queda documentado como destino
de producción (DDL, particiones, RLS, costos, scheduled query) y Power BI recibe
**CSV reales** más medidas DAX y un tema, porque un `.pbix` no se puede generar
en este entorno.

> **Alcance honesto:** `dbt build` se ejecutó localmente y está verde. **No** se
> ejecutó nada en GCP/BigQuery, **no** se creó un `.pbix` y **no** se validaron
> las políticas de IAM en un proyecto real. Todo lo no ejecutado está marcado
> como diseño.

## Evidencia de ejecución

| Evidencia | Resultado real |
|---|---|
| `make build` (dbt 1.12.8, adapter duckdb 1.11.1) | 5 seeds + 7 vistas + 6 tablas + 115 tests |
| Resultado dbt | `PASS=133 WARN=0 ERROR=0 SKIP=0 NO-OP=1 TOTAL=134` |
| Tests | 19 `unique`, 69 `not_null`, 14 `accepted_values`, 10 `relationships`, 3 singulares |
| `make docs` | `target/index.html` + `manifest.json` + `catalog.json` generados |
| `make export` | 6 CSV, 14.250 filas, 2,6 MB, SHA-256 en `manifest.json` |
| Docker `python:3.11-slim` | Imagen construida; run final read-only+tmpfs con `PASS=133` (el run por defecto choca con el disco lleno, ver abajo) |
| Datos | 6.500 pedidos, 13.266 líneas, 1.000 clientes, 250 productos, 1.096 fechas |
| Ventas | 11.616 líneas completadas, 5.693 pedidos, 922 clientes con compra |
| Ingresos netos | 4.050.717,66 € · margen 1.720.206,18 € (42,47 %) |
| BigQuery / Power BI `.pbix` | **No ejecutado / no generado** |

El `NO-OP=1` es la exposición de dbt (no es un test). Los 133 PASS son
5 seeds + 13 modelos + 115 tests.

## Problema

Un e-commerce multicanal necesita responder preguntas de negocio sin recalcular
métricas dispares en cada herramienta:

- ¿Cuánto ingreso neto y margen genera cada mes, canal y categoría?
- ¿Qué categorías aportan margen y cuáles solo volumen?
- ¿Cómo evolucionan ticket medio, clientes con compra y crecimiento YoY/MoM?
- ¿Qué datos están listos para un dashboard y cuáles son PII?

ODYSSEY separa la lógica en capas probadas y publica agregados estables para BI.

## Linaje

```mermaid
flowchart LR
    subgraph RAW["RAW · seeds / landing"]
        C[raw_customers]
        P[raw_products]
        O[raw_orders]
        L[raw_order_lines]
        D[raw_dates]
    end

    subgraph STG["STAGING · views"]
        SC[stg_customers]
        SP[stg_products]
        SO[stg_orders]
        SL[stg_order_lines]
        SD[stg_dates]
    end

    subgraph INT["INTERMEDIATE · views"]
        IO[int_orders_enriched]
        IL[int_order_lines_enriched]
    end

    subgraph MART["MARTS · tables"]
        DC[dim_customers]
        DP[dim_products]
        DD[dim_dates]
        FV[fct_ventas]
        MI[mart_ingresos]
        MR[mart_rentabilidad]
    end

    subgraph BI["POWER BI"]
        CSV[CSV exports]
        PBIX[modelo .pbix<br/>construido por el usuario]
    end

    C --> SC
    P --> SP
    O --> SO
    L --> SL
    D --> SD
    SC --> IO
    SO --> IO
    SD --> IO
    IO --> IL
    SL --> IL
    SP --> IL
    SC --> DC
    SP --> DP
    SD --> DD
    IL --> FV
    DC --> FV
    DP --> FV
    FV --> MI
    IO --> MI
    FV --> MR
    DC --> CSV
    DP --> CSV
    DD --> CSV
    FV --> CSV
    MI --> CSV
    MR --> CSV
    CSV --> PBIX
```

En producción, la capa RAW serían tablas particionadas en BigQuery cargadas
desde GCS; localmente son seeds deterministas para que el proyecto sea
autocontenido y reproducible.

## Capas y granularidad

| Capa | Objetos | Materialización | Grano |
|---|---|---|---|
| RAW | `raw_customers`, `raw_products`, `raw_orders`, `raw_order_lines`, `raw_dates` | seeds | entidad / línea / día |
| STAGING | 5 modelos `stg_*` | vistas | mismo grano, tipado y limpieza |
| INTERMEDIATE | `int_orders_enriched`, `int_order_lines_enriched` | vistas | pedido / línea |
| MARTS | 3 dims, `fct_ventas`, 2 marts | tablas | dimensión / línea / mes-canal / mes-categoría |
| BI | CSV en `powerbi/exports/` | export | igual que marts |

Esquemas resultantes en DuckDB: `odyssey_raw`, `odyssey_staging`,
`odyssey_intermediate`, `odyssey_marts`. En BigQuery, el perfil usa
`dataset=odyssey` y los custom schemas generan `odyssey_raw`, etc.

### Modelo dimensional

- `dim_customers`: 1.000 clientes, clave subrogada `customer_key`, país, ciudad,
  segmento, alta y estado. Incluye 25 clientes sin pedidos.
- `dim_products`: 250 productos, clave subrogada `product_key`, categoría,
  subcategoría, coste y precio.
- `dim_dates`: calendario continuo 2024-01-01 a 2026-12-31 (1.096 días).
- `fct_ventas`: 11.616 líneas de pedidos **completed**, con claves a las tres
  dimensiones, importes, coste, margen, canal, país y segmento.
- `mart_ingresos`: 108 filas (36 meses × 3 canales), ingresos de producto,
  IVA, envío, total facturado, AOV, MoM y acumulado.
- `mart_rentabilidad`: 180 filas (36 meses × 5 categorías), COGS, margen,
  margen %, mix y ranking.

## Métricas y reglas de negocio

| Métrica | Definición |
|---|---|
| Ingresos brutos | `SUM(quantity × unit_price)` antes de descuento |
| Descuentos | `SUM(quantity × unit_price × discount_pct)` |
| Ingresos netos | brutos − descuentos; **sin IVA ni envío** |
| IVA | 21 % sobre el neto de cada línea |
| Envío | coste de la cabecera del pedido; solo en `mart_ingresos` |
| Total facturado | neto + IVA + envío |
| COGS | `SUM(quantity × coste estándar)` |
| Margen bruto | ingresos netos − COGS |
| Margen % | margen bruto / ingresos netos |
| Ticket medio | ingresos netos / pedidos |
| AOV | total facturado / pedidos (`mart_ingresos`) |
| Clientes con compra | clientes distintos con al menos una línea completada |
| Crecimiento YoY | variación vs. mismo período del año anterior (DAX) |
| Crecimiento MoM | variación vs. mes anterior por canal (`mart_ingresos`) |
| Participación | ingresos de la categoría / ingresos del mes |

Reglas:

1. Solo `order_status = 'completed'` entra en ventas. Pendientes, cancelados y
   reembolsados se conservan en staging/intermediate para auditoría, pero no se
   netean en los marts.
2. La línea de pedido es la unidad de detalle; los importes se redondean a 2
   decimales **antes** de agregar para que dbt y BI cuadren al céntimo.
3. El envío se agrega a nivel de pedido; no se prorratea por línea.
4. Una sola moneda: EUR. No hay conversión FX.
5. El margen usa coste estándar actual, no histórico por fecha.

## Datos sintéticos

`scripts/generate_seeds.py` es determinista (`seed=20261212`) y genera:

| Seed | Filas | Notas |
|---|---:|---|
| `raw_customers.csv` | 1.000 | 6 países, 3 segmentos, 25 prospectos sin pedidos |
| `raw_products.csv` | 250 | 5 categorías, 20 subcategorías, 241 activos |
| `raw_orders.csv` | 6.500 | 2024-01-01 a 2026-12-10; 5.693 completed |
| `raw_order_lines.csv` | 13.266 | 1-4 líneas por pedido, descuentos 0-25 % |
| `raw_dates.csv` | 1.096 | calendario completo 2024-2026 |

Distribución de pedidos: 5.693 completed, 446 cancelled, 282 refunded, 79
pending. Los pedidos recientes tienen más pendientes para probar la regla de
negocio. Los nombres y emails son ficticios.

## Tests y documentación dbt

| Tipo | Cantidad | Dónde |
|---|---:|---|
| `unique` | 19 | claves de staging, dims, fact y marts |
| `not_null` | 69 | claves, fechas e importes |
| `accepted_values` | 14 | estados, canales, segmentos, países, categorías |
| `relationships` | 10 | FKs de staging, intermediate y fact hacia dims |
| Singulares | 3 | aritmética y reconciliación |

Tests singulares:

- `assert_fct_ventas_arithmetic.sql`: neto = bruto − descuento, margen = neto −
  coste, sin importes negativos, margen coherente.
- `assert_mart_ingresos_reconciles.sql`: `mart_ingresos` vs. `fct_ventas` y
  conteo de pedidos, tolerancia 1 céntimo.
- `assert_mart_rentabilidad_reconciles.sql`: margen, COGS e ingresos por
  categoría/mes vs. fact.

`make docs` genera la documentación navegable con descripciones de modelos y
columnas, metadatos de capa/grano y la exposición `odyssey_powerbi`.

No se usa `packages.yml`: todos los tests son nativos de dbt o SQL singular. Se
evita una dependencia externa innecesaria (dbt-utils) para mantener el build
liviano y reproducible.

## Perfiles dbt

`odyssey/profiles.yml`:

- **`dev` (target por defecto):** DuckDB en `odyssey/target/odyssey.duckdb`,
  schema `odyssey`, 4 threads. Sin credenciales.
- **`bigquery`:** `method: oauth` (ADC), `GCP_PROJECT_ID`, `BQ_DATASET`,
  `BQ_LOCATION`, `BQ_MAX_BYTES_BILLED`, timeout y prioridad. No ejecutado.

El Makefile exporta `DBT_PROFILES_DIR` y desactiva telemetría. `make build
DBT_TARGET=bigquery` es posible en un entorno con credenciales, pero no se hizo.

## BigQuery (diseño, no ejecutado)

`bigquery/` contiene:

- `ddl.sql`: datasets; raw particionado por `order_date` y clusterizado;
  `fct_ventas` particionada por fecha y clusterizada por cliente/producto; marts
  mensuales particionados por `month_start_date`; `kpi_diario`; retención de 5
  años y `require_partition_filter` en tablas grandes.
- `access_policies.sql`: grants por dataset, RLS por país en `fct_ventas` y
  `dim_customers`, y nota de policy tags para PII (email/nombre).
- `scheduled_query_daily_kpi.sql`: `MERGE` idempotente del KPI de ayer por canal.
- `create_scheduled_query.sh`: alta con `bq query --schedule`.
- `costs.md`: supuestos, escenarios, dry run y auditoría de bytes.
- `README.md`: orden de despliegue y decisiones físicas.

Los modelos aplican `partition_by`/`cluster_by` solo si `target.type ==
'bigquery'`; DuckDB local no se ve afectado. **Nada de esto se ejecutó**: no hay
proyecto, credenciales ni facturación. Como validación estática, `ddl.sql`
(16 statements) y la scheduled query (1 statement) se parsearon con
`sqlglot` en dialecto `bigquery`; eso comprueba sintaxis, no semántica ni IAM.

## Power BI (artefactos, sin `.pbix`)

`powerbi/` contiene:

- `exports/`: 6 CSV reales + `manifest.json` con filas, columnas, bytes y
  SHA-256. Total: 14.250 filas, 2,6 MB.
- `measures.dax`: 45 medidas de ventas, margen, clientes, time intelligence y
  marts mensuales.
- `theme.json`: paleta y estilos.
- `model.md`: diagrama estrella, relaciones, tipos, importación paso a paso,
  totales de control, RLS y límites.
- `README.md`: inicio rápido y actualización.

**No se puede generar el `.pbix` aquí.** Power BI Desktop es una app GUI de
Windows y el formato es binario propietario; no se simula ni se incluye una
captura falsa. El usuario construye el modelo siguiendo `model.md` en unos
minutos.

## Costos

Con < 20 MB lógicos, el dataset demo cuesta céntimos (estimación < 0,05 USD/mes
con 300 consultas de 10 MB). El riesgo está en escanear sin filtros: el documento
`bigquery/costs.md` compara escenarios 10×/100× y muestra cómo un full scan
repetido multiplica el costo por ~4 en ese escenario, y mucho más al crecer la
frecuencia o eliminar los filtros de fecha. Controles: particiones,
clustering, `maximum_bytes_billed`, `require_partition_filter`, dry run,
auditoría en `INFORMATION_SCHEMA.JOBS_BY_PROJECT`, cuotas y alertas.

> Las tarifas (6,25 USD/TiB on-demand, 0,02/0,01 USD/GiB-mes) son supuestos de
> referencia US; verifica la tarifa vigente. No hay factura ni proyecto GCP.

## Límites y decisiones honestas

- **GCP no ejecutado:** DDL, IAM, RLS, scheduled query y perfil BigQuery son
  artefactos revisados estáticamente, no validados en la nube.
- **SQL probado en DuckDB:** se usa SQL portable (`STRING`, `NUMERIC`, `DATE`,
  `CAST`, window functions), pero el runtime BigQuery no se ejecutó.
- **Sin `.pbix`:** solo CSV, DAX, tema y documentación.
- **Sin histórico de costes:** el margen usa el coste estándar actual; un margen
  histórico real requeriría `dim_product_cost_history` y SCD2.
- **Sin devoluciones netas:** los pedidos refunded se excluyen completos; no se
  calcula devolución parcial ni reembolso prorrateado.
- **Sin envío por línea:** el envío vive en la cabecera; se agrega en
  `mart_ingresos`, no en `fct_ventas`.
- **Una moneda:** EUR; no hay FX.
- **2026 parcial:** datos hasta 2026-12-10; los YoY de fin de año no son
  comparables todavía.
- **Datos sintéticos:** no son datos reales; los emails son PII ficticia y en
  producción requieren policy tags.
- **RLS de Power BI:** los marts mensuales son globales (sin país); no se pueden
  filtrar por región con RLS. Las páginas de marts deben restringirse a Finanzas
  o crear marts por país.
- **Sin packages dbt:** no hay `packages.yml` porque no se necesita.

## Comandos y resultados

```bash
cd /home/nicolas/ai-data-portfolio/projects/09-odyssey-analytics

make bootstrap   # .venv + dbt-core==1.12.8 + dbt-duckdb==1.11.1
make build       # dbt deps + dbt build --target dev
make test        # build + dbt test
make docs        # documentación dbt navegable
make export      # CSV + manifest para Power BI
make lint        # JSON + Python + bash -n
make verify      # build + export
```

Salida real de `make build` (resumen):

```text
Registered adapter: duckdb=1.11.1
Found 13 models, 115 data tests, 5 seeds, 1 exposure
Finished running 1 exposure, 5 seeds, 6 table models, 115 data tests, 7 view models
Completed successfully
Done. PASS=133 WARN=0 ERROR=0 SKIP=0 NO-OP=1 TOTAL=134
```

`make export` real:

```text
DimCustomers         1,000 filas   9 columnas
DimProducts            250 filas   9 columnas
DimDates             1,096 filas  14 columnas
FctVentas           11,616 filas  29 columnas
MartIngresos           108 filas  21 columnas
MartRentabilidad       180 filas  14 columnas
Manifest: powerbi/exports/manifest.json
```

## Docker

`Dockerfile` usa `python:3.11-slim`, instala `dbt-core==1.12.8` y
`dbt-duckdb==1.11.1`, corre como usuario no root y ejecuta `dbt build` al
arrancar. La imagen se construyó correctamente en este host:

```bash
newgrp docker -c 'docker build -t odyssey-analytics:local .'
newgrp docker -c 'docker run --rm odyssey-analytics:local'
```

El **primer** run por defecto ejecutó la demo completa con
`PASS=133 WARN=0 ERROR=0 SKIP=0 NO-OP=1 TOTAL=134` y 115 tests. Tras unos
ajustes menores de SQL se reconstruyó la imagen; el run por defecto posterior
falló al escribir en el contenedor con:

```text
OSError(28, 'No space left on device')
```

La causa es el disco raíz del host al 100 % (`/dev/nvme0n1p2`, 47G/49G usados,
0 disponibles), no el modelo. Para verificar la imagen final sin escribir en el
overlay se ejecutó en modo read-only con tmpfs para las rutas de dbt:

```bash
newgrp docker -c 'docker run --rm --read-only -e HOME=/tmp/odyssey-home \
  --tmpfs /tmp:rw,size=256m \
  --tmpfs /app/odyssey/target:rw,size=256m \
  --tmpfs /app/odyssey/logs:rw,size=64m \
  odyssey-analytics:local \
  sh -c "cd odyssey && dbt build --target dev --no-use-colors"'
```

Resultado: `PASS=133 WARN=0 ERROR=0 SKIP=0 NO-OP=1 TOTAL=134` con 115 tests.
Se omite `dbt deps` en ese comando porque no hay `packages.yml` y el filesystem
read-only impediría crear `dbt_packages`; el CMD por defecto sí lo incluye y
funcionó en el primer run con disco disponible. Ambos contenedores se lanzaron
con `--rm`; no queda ninguna instancia ODYSSEY corriendo (`docker ps --filter
ancestor=odyssey-analytics:local` vacío). En este host el daemon requiere el
grupo `docker`; se usó `newgrp` y no `sudo`.

## Estructura

```text
09-odyssey-analytics/
├── Makefile
├── Dockerfile
├── requirements.txt
├── README.md
├── .gitignore / .dockerignore
├── odyssey/
│   ├── dbt_project.yml
│   ├── profiles.yml
│   ├── seeds/                  # 5 CSV sintéticos
│   ├── models/
│   │   ├── staging/            # 5 views + schema.yml
│   │   ├── intermediate/       # 2 views + schema.yml
│   │   └── marts/              # 3 dims + fct + 2 marts + schema/exposure
│   └── tests/                  # 3 tests singulares
├── bigquery/
│   ├── ddl.sql
│   ├── access_policies.sql
│   ├── scheduled_query_daily_kpi.sql
│   ├── create_scheduled_query.sh
│   ├── costs.md
│   └── README.md
├── powerbi/
│   ├── measures.dax
│   ├── theme.json
│   ├── model.md
│   ├── README.md
│   └── exports/                # CSV reales + manifest
└── scripts/
    ├── generate_seeds.py
    └── export_marts.py
```

## Reproducibilidad

- Python local probado: 3.14.10. Docker: 3.11. dbt requiere >= 3.10.
- Seeds deterministas; dos ejecuciones generan los mismos CSV.
- `odyssey/target/` (DB DuckDB, manifests, docs) y `.venv` están ignorados por
  git; los CSV de `powerbi/exports/` sí se versionan como evidencia.
- No se hicieron commits ni se modificó ningún archivo de otros proyectos o de
  la raíz del portafolio. Los logs temporales y la imagen Docker usados para la
  verificación quedan fuera del árbol de archivos del proyecto.
