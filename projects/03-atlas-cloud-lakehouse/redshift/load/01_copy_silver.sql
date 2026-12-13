-- COPY de silver y cuarentena desde S3 curated.
--
-- Uso:
--   psql -h "$ENDPOINT" -p 5439 -U atlas_admin -d atlas \
--     -v iam_role="arn:aws:iam::<ACCOUNT_ID>:role/atlas-dev-redshift" \
--     -v silver_s3_uri="s3://.../silver/orders/" \
--     -v quarantine_s3_uri="s3://.../quarantine/silver_orders/" \
--     -f redshift/load/01_copy_silver.sql
--
-- El Parquet de Spark contiene exactamente las columnas de las tablas, en el
-- mismo orden. COPY desde formato columnar inserta por posición y exige el
-- mismo número de columnas; no se usa lista de columnas. Los JSON malformados
-- de bronze no se cargan aquí: se conservan en cuarentena raw para inspección.

\set ON_ERROR_STOP on
\timing on

\if :{?iam_role}
\else
    \echo 'ERROR: falta -v iam_role=...'
    \quit
\endif

\if :{?silver_s3_uri}
\else
    \echo 'ERROR: falta -v silver_s3_uri=...'
    \quit
\endif

\if :{?quarantine_s3_uri}
\else
    \echo 'ERROR: falta -v quarantine_s3_uri=...'
    \quit
\endif

TRUNCATE atlas_staging.orders;
TRUNCATE atlas_staging.quarantine_orders;

COPY atlas_staging.orders
FROM :'silver_s3_uri'
IAM_ROLE :'iam_role'
FORMAT AS PARQUET;

COPY atlas_staging.quarantine_orders
FROM :'quarantine_s3_uri'
IAM_ROLE :'iam_role'
FORMAT AS PARQUET;

ANALYZE atlas_staging.orders;
ANALYZE atlas_staging.quarantine_orders;

SELECT
    'staging.orders' AS table_name,
    COUNT(*) AS rows_loaded
FROM atlas_staging.orders
UNION ALL
SELECT
    'staging.quarantine_orders' AS table_name,
    COUNT(*) AS rows_loaded
FROM atlas_staging.quarantine_orders;
