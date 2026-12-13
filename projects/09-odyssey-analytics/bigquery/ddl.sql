-- =============================================================================
-- ODYSSEY · BigQuery DDL de referencia
-- =============================================================================
-- NO EJECUTADO en este repositorio: no hay proyecto GCP ni credenciales.
--
-- Orden recomendado:
--   1. gcloud config set project "$GCP_PROJECT_ID"
--   2. bq query --use_legacy_sql=false < bigquery/ddl.sql
--   3. dbt build --target bigquery   (dbt crea staging/intermediate/marts)
--   4. bq query --use_legacy_sql=false < bigquery/access_policies.sql
--
-- Las secciones de marts documentan el esquema y las opciones de gobierno que
-- dbt aplica vía config() en los modelos. `CREATE TABLE IF NOT EXISTS` evita
-- sobrescribir tablas existentes; dbt es el dueño del DDL de marts.
-- =============================================================================

-- -----------------------------------------------------------------------------
-- Datasets
-- -----------------------------------------------------------------------------
CREATE SCHEMA IF NOT EXISTS odyssey_raw
OPTIONS (
    location = 'US',
    labels = [('project', 'odyssey'), ('layer', 'raw'), ('owner', 'data-engineering')]
);

CREATE SCHEMA IF NOT EXISTS odyssey_staging
OPTIONS (
    location = 'US',
    labels = [('project', 'odyssey'), ('layer', 'staging'), ('owner', 'analytics-engineering')]
);

CREATE SCHEMA IF NOT EXISTS odyssey_intermediate
OPTIONS (
    location = 'US',
    labels = [('project', 'odyssey'), ('layer', 'intermediate'), ('owner', 'analytics-engineering')]
);

CREATE SCHEMA IF NOT EXISTS odyssey_marts
OPTIONS (
    location = 'US',
    labels = [('project', 'odyssey'), ('layer', 'marts'), ('owner', 'analytics-engineering')]
);

-- -----------------------------------------------------------------------------
-- RAW: landing. En producción se carga desde GCS/Dataflow; los seeds locales
-- replican estas columnas para la demo con DuckDB.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS odyssey_raw.customers (
    customer_id STRING NOT NULL,
    first_name STRING,
    last_name STRING,
    email STRING,
    country STRING,
    city STRING,
    segment STRING,
    signup_date DATE,
    is_active BOOL,
    _ingested_at TIMESTAMP
)
CLUSTER BY country, segment
OPTIONS (description = 'Clientes de e-commerce; email es PII. Una fila por customer_id.');

CREATE TABLE IF NOT EXISTS odyssey_raw.products (
    product_id STRING NOT NULL,
    product_name STRING,
    category STRING,
    subcategory STRING,
    unit_cost NUMERIC,
    unit_price NUMERIC,
    launch_date DATE,
    is_active BOOL,
    _ingested_at TIMESTAMP
)
CLUSTER BY category, subcategory
OPTIONS (description = 'Catálogo de productos; coste estándar en EUR.');

CREATE TABLE IF NOT EXISTS odyssey_raw.orders (
    order_id STRING NOT NULL,
    customer_id STRING NOT NULL,
    order_date DATE NOT NULL,
    order_status STRING,
    channel STRING,
    shipping_cost NUMERIC,
    currency STRING,
    _ingested_at TIMESTAMP
)
PARTITION BY order_date
CLUSTER BY customer_id, channel
OPTIONS (
    description = 'Cabecera de pedidos; partición diaria y retención de 5 años.',
    require_partition_filter = TRUE,
    partition_expiration_days = 1825
);

CREATE TABLE IF NOT EXISTS odyssey_raw.order_lines (
    order_line_id STRING NOT NULL,
    order_id STRING NOT NULL,
    order_date DATE NOT NULL,  -- desnormalizada para particionar la landing
    product_id STRING NOT NULL,
    quantity INT64,
    unit_price NUMERIC,
    discount_pct NUMERIC,
    tax_pct NUMERIC,
    _ingested_at TIMESTAMP
)
PARTITION BY order_date
CLUSTER BY order_id, product_id
OPTIONS (
    description = 'Líneas de pedido; order_date se añade en la ingesta para particionar.',
    require_partition_filter = TRUE,
    partition_expiration_days = 1825
);

CREATE TABLE IF NOT EXISTS odyssey_raw.dates (
    date_key INT64 NOT NULL,
    date_day DATE NOT NULL,
    year INT64,
    quarter INT64,
    month INT64,
    month_name STRING,
    month_short STRING,
    year_month STRING,
    month_start_date DATE,
    day_of_month INT64,
    day_of_week INT64,
    day_name STRING,
    is_weekend BOOL,
    week_of_year INT64
)
OPTIONS (description = 'Calendario continuo 2024-01-01 a 2026-12-31.');

-- -----------------------------------------------------------------------------
-- MARTS: esquema gobernado. dbt crea estas tablas con config() específico de
-- BigQuery (partition_by / cluster_by) al ejecutar con --target bigquery.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS odyssey_marts.dim_customers (
    customer_key INT64 NOT NULL,
    customer_id STRING NOT NULL,
    full_name STRING,
    email STRING,
    country STRING,
    city STRING,
    segment STRING,
    signup_date DATE,
    is_active BOOL
)
CLUSTER BY country, segment
OPTIONS (description = 'Dimensión cliente con clave subrogada; email sujeto a policy tag.');

CREATE TABLE IF NOT EXISTS odyssey_marts.dim_products (
    product_key INT64 NOT NULL,
    product_id STRING NOT NULL,
    product_name STRING,
    category STRING,
    subcategory STRING,
    unit_cost NUMERIC,
    unit_price NUMERIC,
    launch_date DATE,
    is_active BOOL
)
CLUSTER BY category, subcategory
OPTIONS (description = 'Dimensión producto con coste estándar y precio de catálogo.');

CREATE TABLE IF NOT EXISTS odyssey_marts.dim_dates (
    date_key INT64 NOT NULL,
    date_day DATE NOT NULL,
    year INT64,
    quarter INT64,
    month INT64,
    month_name STRING,
    month_short STRING,
    year_month STRING,
    month_start_date DATE,
    day_of_month INT64,
    day_of_week INT64,
    day_name STRING,
    is_weekend BOOL,
    week_of_year INT64
)
OPTIONS (description = 'Dimensión fecha; marcar como tabla de fechas en Power BI.');

CREATE TABLE IF NOT EXISTS odyssey_marts.fct_ventas (
    order_line_id STRING NOT NULL,
    order_id STRING NOT NULL,
    order_date DATE NOT NULL,
    date_key INT64,
    year INT64,
    month INT64,
    year_month STRING,
    month_start_date DATE,
    customer_key INT64,
    customer_id STRING,
    product_key INT64,
    product_id STRING,
    order_status STRING,
    channel STRING,
    country STRING,
    segment STRING,
    category STRING,
    subcategory STRING,
    quantity INT64,
    unit_price NUMERIC,
    discount_pct NUMERIC,
    tax_pct NUMERIC,
    gross_amount NUMERIC,
    discount_amount NUMERIC,
    net_amount NUMERIC,
    tax_amount NUMERIC,
    cost_amount NUMERIC,
    gross_margin NUMERIC,
    margin_pct NUMERIC
)
PARTITION BY order_date
CLUSTER BY customer_key, product_key
OPTIONS (
    description = 'Hechos de ventas a granularidad de línea; solo pedidos completed.',
    require_partition_filter = TRUE
);

CREATE TABLE IF NOT EXISTS odyssey_marts.mart_ingresos (
    ingresos_key STRING NOT NULL,
    year INT64,
    month INT64,
    year_month STRING,
    month_start_date DATE,
    channel STRING,
    orders INT64,
    customers INT64,
    units INT64,
    gross_revenue NUMERIC,
    discount_amount NUMERIC,
    net_revenue NUMERIC,
    tax_amount NUMERIC,
    shipping_revenue NUMERIC,
    total_revenue NUMERIC,
    net_revenue_per_order NUMERIC,
    avg_order_value NUMERIC,
    net_revenue_per_customer NUMERIC,
    discount_rate NUMERIC,
    revenue_mom_pct NUMERIC,
    cumulative_net_revenue NUMERIC
)
PARTITION BY month_start_date
CLUSTER BY channel
OPTIONS (description = 'Mart mensual de ingresos por canal; grano mes × canal.');

CREATE TABLE IF NOT EXISTS odyssey_marts.mart_rentabilidad (
    rentabilidad_key STRING NOT NULL,
    year INT64,
    month INT64,
    year_month STRING,
    month_start_date DATE,
    category STRING,
    units INT64,
    net_revenue NUMERIC,
    cogs NUMERIC,
    gross_margin NUMERIC,
    margin_pct NUMERIC,
    revenue_share NUMERIC,
    gross_margin_per_unit NUMERIC,
    margin_rank INT64
)
PARTITION BY month_start_date
CLUSTER BY category
OPTIONS (description = 'Mart mensual de rentabilidad por categoría; grano mes × categoría.');

-- Snapshot operativo diario, escrito por la scheduled query.
CREATE TABLE IF NOT EXISTS odyssey_marts.kpi_diario (
    report_date DATE NOT NULL,
    channel STRING NOT NULL,
    orders INT64,
    units INT64,
    net_revenue NUMERIC,
    gross_margin NUMERIC,
    margin_pct NUMERIC,
    loaded_at TIMESTAMP
)
PARTITION BY report_date
CLUSTER BY channel
OPTIONS (
    description = 'KPI diario por canal; escritura idempotente desde scheduled query.'
);
