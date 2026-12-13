-- =============================================================================
-- ODYSSEY · Políticas de acceso BigQuery
-- =============================================================================
-- NO EJECUTADO. Requiere BigQuery Admin/Owner y grupos reales de Workspace.
-- Sustituye los dominios example.com por los grupos de tu organización.
--
-- Orden: ejecutar DESPUÉS de `dbt build --target bigquery`, porque las row
-- access policies necesitan que exista odyssey_marts.fct_ventas.
--
-- Además de estos grants, cada identidad que ejecute consultas necesita
-- roles/bigquery.jobUser a nivel de proyecto. Ejemplo (fuera de SQL):
--   gcloud projects add-iam-policy-binding "$GCP_PROJECT_ID" \
--     --member="group:bi-analytics@example.com" \
--     --role="roles/bigquery.jobUser"
-- =============================================================================

-- -----------------------------------------------------------------------------
-- RAW: solo ingeniería de datos e ingesta. BI no lee la landing.
-- -----------------------------------------------------------------------------
GRANT `roles/bigquery.dataEditor`
ON SCHEMA `odyssey_raw`
TO "group:data-engineering@example.com";

GRANT `roles/bigquery.dataViewer`
ON SCHEMA `odyssey_raw`
TO "serviceAccount:ingestion-sa@odyssey-demo.iam.gserviceaccount.com";

-- -----------------------------------------------------------------------------
-- STAGING / INTERMEDIATE: equipo de analytics engineering. Sin acceso BI.
-- -----------------------------------------------------------------------------
GRANT `roles/bigquery.dataEditor`
ON SCHEMA `odyssey_staging`
TO "group:data-engineering@example.com";

GRANT `roles/bigquery.dataViewer`
ON SCHEMA `odyssey_staging`
TO "group:analytics-engineering@example.com";

GRANT `roles/bigquery.dataEditor`
ON SCHEMA `odyssey_intermediate`
TO "group:data-engineering@example.com";

GRANT `roles/bigquery.dataViewer`
ON SCHEMA `odyssey_intermediate`
TO "group:analytics-engineering@example.com";

-- -----------------------------------------------------------------------------
-- MARTS: consumo gobernado por BI y Finanzas.
-- -----------------------------------------------------------------------------
GRANT `roles/bigquery.dataViewer`
ON SCHEMA `odyssey_marts`
TO "group:bi-analytics@example.com";

GRANT `roles/bigquery.dataViewer`
ON SCHEMA `odyssey_marts`
TO "group:finance-readonly@example.com";

GRANT `roles/bigquery.dataEditor`
ON SCHEMA `odyssey_marts`
TO "group:data-engineering@example.com";

-- -----------------------------------------------------------------------------
-- Row-level security en fct_ventas (país del cliente).
-- Si existen row policies, un usuario con dataViewer que no esté cubierto por
-- ninguna política verá 0 filas. Los Owner/Admin del proyecto pueden saltarse
-- RLS según la configuración de IAM: verifica antes de asumir aislamiento.
-- -----------------------------------------------------------------------------
CREATE OR REPLACE ROW ACCESS POLICY rls_finance_all
ON `odyssey_marts.fct_ventas`
GRANT TO ("group:finance-readonly@example.com")
FILTER USING (TRUE);

CREATE OR REPLACE ROW ACCESS POLICY rls_spain
ON `odyssey_marts.fct_ventas`
GRANT TO ("group:bi-spain@example.com")
FILTER USING (country = "ES");

CREATE OR REPLACE ROW ACCESS POLICY rls_latam
ON `odyssey_marts.fct_ventas`
GRANT TO ("group:bi-latam@example.com")
FILTER USING (country IN ("MX", "AR", "CO", "CL", "PE"));

-- RLS equivalente en dimensiones si se exponen directamente.
CREATE OR REPLACE ROW ACCESS POLICY rls_customers_spain
ON `odyssey_marts.dim_customers`
GRANT TO ("group:bi-spain@example.com")
FILTER USING (country = "ES");

CREATE OR REPLACE ROW ACCESS POLICY rls_customers_latam
ON `odyssey_marts.dim_customers`
GRANT TO ("group:bi-latam@example.com")
FILTER USING (country IN ("MX", "AR", "CO", "CL", "PE"));

-- -----------------------------------------------------------------------------
-- PII (email, nombre): aplicar un policy tag de Dataplex a
-- dim_customers.email y dim_customers.full_name. El policy tag se crea en una
-- taxonomía de Dataplex y se asigna actualizando el esquema de la tabla; no se
-- automatiza aquí porque requiere permisos de Data Catalog y un proyecto real.
-- Los roles con acceso al dato en claro deben limitarse a un grupo de confianza
-- (p. ej. data-engineering + compliance); BI consume email solo si es necesario.
-- -----------------------------------------------------------------------------
