-- Redshift Spectrum sobre la capa gold del Glue Data Catalog.
--
-- Prerrequisito: el crawler gold ya catalogó s3://.../gold/daily_sales/ y la
-- tabla external se llama daily_sales. El rol IAM necesita glue:GetTable,
-- glue:GetPartitions y s3:GetObject (lo aplica el módulo iam de Terraform).
--
-- Uso:
--   psql ... \
--     -v iam_role="arn:aws:iam::..." \
--     -v glue_database="atlas_dev_gold" \
--     -f redshift/spectrum/01_external_schema.sql

\set ON_ERROR_STOP on

\if :{?iam_role}
\else
    \echo 'ERROR: falta -v iam_role=...'
    \quit
\endif

\if :{?glue_database}
\else
    \echo 'ERROR: falta -v glue_database=...'
    \quit
\endif

CREATE EXTERNAL SCHEMA IF NOT EXISTS atlas_spectrum
FROM DATA CATALOG
DATABASE :'glue_database'
IAM_ROLE :'iam_role';

-- En Spectrum no se otorgan privilegios sobre una external table individual:
-- se otorgan sobre el external schema / todas sus tablas.
GRANT USAGE ON SCHEMA atlas_spectrum TO GROUP atlas_analyst;
GRANT SELECT ON ALL TABLES IN SCHEMA atlas_spectrum TO GROUP atlas_analyst;

-- Validación de que la tabla está visible; si falla, ejecutar el crawler gold.
SELECT
    order_date,
    category,
    currency,
    order_count,
    units_sold,
    gross_revenue_cents
FROM atlas_spectrum.daily_sales
ORDER BY order_date DESC, category, currency
LIMIT 20;
