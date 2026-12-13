-- Grupo de solo lectura para consumidores de BI.
-- psql no tiene CREATE GROUP IF NOT EXISTS; \gexec hace la creación idempotente
-- consultando el catálogo. Ejecutar una vez por base de datos.

\set ON_ERROR_STOP on

SELECT 'CREATE GROUP atlas_analyst'
WHERE NOT EXISTS (
    SELECT 1 FROM pg_group WHERE groname = 'atlas_analyst'
)
\gexec
