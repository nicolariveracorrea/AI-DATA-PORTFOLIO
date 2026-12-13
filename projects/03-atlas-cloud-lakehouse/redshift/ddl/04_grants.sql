-- Privilegios mínimos para el grupo de BI.
-- Ejecutar después de crear las tablas. Si se añaden tablas nuevas, repetir
-- el GRANT SELECT ON ALL TABLES; no se usa ALTER DEFAULT PRIVILEGES porque no
-- está disponible en todas las versiones de Redshift.

\set ON_ERROR_STOP on

GRANT USAGE ON SCHEMA atlas_analytics TO GROUP atlas_analyst;
GRANT SELECT ON ALL TABLES IN SCHEMA atlas_analytics TO GROUP atlas_analyst;

-- staging y quality no se exponen al grupo de BI.
REVOKE ALL ON SCHEMA atlas_staging FROM GROUP atlas_analyst;
REVOKE ALL ON SCHEMA atlas_quality FROM GROUP atlas_analyst;
