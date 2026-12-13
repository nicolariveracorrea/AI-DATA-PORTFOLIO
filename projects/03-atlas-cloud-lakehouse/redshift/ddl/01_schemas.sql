-- ATLAS / Redshift Serverless
-- Ejecutar como usuario administrador con psql.
-- Los esquemas separan carga, consumo, calidad y acceso externo.

\set ON_ERROR_STOP on

CREATE SCHEMA IF NOT EXISTS atlas_staging;
CREATE SCHEMA IF NOT EXISTS atlas_analytics;
CREATE SCHEMA IF NOT EXISTS atlas_quality;

-- El esquema public no debe ser un espacio de trabajo compartido.
REVOKE CREATE ON SCHEMA public FROM PUBLIC;

COMMENT ON SCHEMA atlas_staging IS 'Aterrizaje efímero de silver (COPY desde S3 curated)';
COMMENT ON SCHEMA atlas_analytics IS 'Modelo servido a BI: fact_orders y daily_sales';
COMMENT ON SCHEMA atlas_quality IS 'Resultados de calidad y reconciliación';
