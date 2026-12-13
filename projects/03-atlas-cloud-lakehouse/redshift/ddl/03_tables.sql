-- Tablas internas de Redshift.
-- El número, orden y tipo de las columnas de staging.orders deben coincidir
-- exactamente con el Parquet silver de Glue: COPY desde Parquet inserta por
-- posición y no admite lista de columnas.

\set ON_ERROR_STOP on

CREATE TABLE IF NOT EXISTS atlas_staging.orders (
    order_id        VARCHAR(32)     NOT NULL,
    customer_id     VARCHAR(32)     NOT NULL,
    order_ts        TIMESTAMP       NOT NULL,
    status          VARCHAR(16)     NOT NULL,
    product_id      VARCHAR(32)     NOT NULL,
    category        VARCHAR(32)     NOT NULL,
    quantity        INTEGER         NOT NULL,
    unit_price      NUMERIC(14, 2)  NOT NULL,
    currency        VARCHAR(3)      NOT NULL,
    channel         VARCHAR(16)     NOT NULL,
    updated_at      TIMESTAMP       NOT NULL,
    _source_file    VARCHAR(1024),
    _ingest_ts      TIMESTAMP,
    _silver_ts      TIMESTAMP
)
DISTSTYLE EVEN
SORTKEY (order_ts);

COMMENT ON TABLE atlas_staging.orders IS
    'Copia completa de silver válido; se trunca y recarga desde S3 en cada batch';

CREATE TABLE IF NOT EXISTS atlas_staging.quarantine_orders (
    order_id        VARCHAR(64),
    customer_id     VARCHAR(64),
    order_ts        VARCHAR(64),
    status          VARCHAR(64),
    product_id      VARCHAR(64),
    category        VARCHAR(64),
    quantity        VARCHAR(64),
    unit_price      VARCHAR(64),
    currency        VARCHAR(64),
    channel         VARCHAR(64),
    updated_at      VARCHAR(64),
    _source_file    VARCHAR(1024),
    _ingest_ts      TIMESTAMP,
    _silver_ts      TIMESTAMP,
    _errors         VARCHAR(65535)
)
DISTSTYLE EVEN;

COMMENT ON TABLE atlas_staging.quarantine_orders IS
    'Registros rechazados con motivos; columnas raw como texto para no perder el valor original';

CREATE TABLE IF NOT EXISTS atlas_analytics.fact_orders (
    order_id        VARCHAR(32)     NOT NULL,
    customer_id     VARCHAR(32)     NOT NULL,
    order_ts        TIMESTAMP       NOT NULL,
    order_date      DATE            NOT NULL,
    status          VARCHAR(16)     NOT NULL,
    product_id      VARCHAR(32)     NOT NULL,
    category        VARCHAR(32)     NOT NULL,
    quantity        INTEGER         NOT NULL,
    unit_price      NUMERIC(14, 2)  NOT NULL,
    gross_revenue   NUMERIC(16, 2)  NOT NULL,
    currency        VARCHAR(3)      NOT NULL,
    channel         VARCHAR(16)     NOT NULL,
    _source_file    VARCHAR(1024),
    loaded_at       TIMESTAMP       DEFAULT GETDATE()
)
DISTSTYLE KEY
DISTKEY (customer_id)
SORTKEY (order_date, order_ts);

COMMENT ON TABLE atlas_analytics.fact_orders IS
    'Pedidos facturables (paid/shipped/delivered); una fila por order_id';

CREATE TABLE IF NOT EXISTS atlas_analytics.daily_sales (
    order_date       DATE           NOT NULL,
    category         VARCHAR(32)    NOT NULL,
    currency         VARCHAR(3)     NOT NULL,
    order_count      BIGINT         NOT NULL,
    units_sold       BIGINT         NOT NULL,
    gross_revenue    NUMERIC(16, 2) NOT NULL,
    avg_order_value  NUMERIC(16, 2) NOT NULL,
    refreshed_at     TIMESTAMP      DEFAULT GETDATE()
)
DISTSTYLE ALL
SORTKEY (order_date);

COMMENT ON TABLE atlas_analytics.daily_sales IS
    'Agregado de consumo; se recalcula desde fact_orders en cada batch';

-- Redshift no documenta CHECK en CREATE TABLE; el dominio PASS/WARN/FAIL
-- se controla en los INSERT de quality/01_quality_checks.sql.
CREATE TABLE IF NOT EXISTS atlas_quality.check_results (
    run_id          VARCHAR(64)     NOT NULL,
    check_name      VARCHAR(128)    NOT NULL,
    layer           VARCHAR(32)     NOT NULL,
    status          VARCHAR(8)      NOT NULL,
    observed_value  DOUBLE PRECISION,
    expected_value  VARCHAR(256),
    details         VARCHAR(1024),
    checked_at      TIMESTAMP       DEFAULT GETDATE()
)
DISTSTYLE EVEN
SORTKEY (checked_at);

COMMENT ON TABLE atlas_quality.check_results IS
    'Resultado idempotente por run_id de los checks de calidad';

CREATE TABLE IF NOT EXISTS atlas_quality.reconciliation_results (
    run_id              VARCHAR(64)     NOT NULL,
    order_date          DATE,
    category            VARCHAR(32),
    currency            VARCHAR(3),
    warehouse_revenue   NUMERIC(16, 2),
    lake_revenue        NUMERIC(16, 2),
    revenue_diff        NUMERIC(16, 2),
    tolerance           NUMERIC(16, 2)  NOT NULL DEFAULT 0.01,
    status              VARCHAR(8)      NOT NULL,
    checked_at          TIMESTAMP       DEFAULT GETDATE()
)
DISTSTYLE EVEN
SORTKEY (checked_at);

COMMENT ON TABLE atlas_quality.reconciliation_results IS
    'Comparación por día/categoría/moneda entre daily_sales interno y Spectrum gold';
