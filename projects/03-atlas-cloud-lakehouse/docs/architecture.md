# Arquitectura ATLAS

## Objetivo y alcance

ATLAS implementa un lakehouse batch para pedidos de retail:

1. Los eventos llegan como JSON Lines a un bucket S3 raw versionado.
2. Glue transforma en tres capas: bronze (normalización/Parquet), silver (tipado, dedupe, validación) y gold (agregados).
3. Los crawlers catalogan raw, silver y gold en Glue Data Catalog.
4. Redshift Serverless carga silver con COPY y publica tablas internas para BI; Spectrum lee gold desde el catálogo.
5. Checks SQL y reconciliación verifican que warehouse y lake coinciden.

No es un pipeline de streaming, no implementa CDC ni MERGE, y no se ejecutó en AWS. El diseño prioriza claridad, seguridad y bajo costo de demo.

## Componentes

| Componente | Responsabilidad | Fuera de alcance |
|------------|------------------|------------------|
| S3 raw | Fuente inmutable, versionada, cifrada, con lifecycle y logs | Ingesta en tiempo real |
| Glue bronze/silver/gold | Transformación PySpark; cuarentena; agregados | CDC, MERGE incremental |
| Glue Data Catalog | Metadatos y particiones | Lake Formation, gobierno fino |
| Redshift Serverless | Carga, modelado, calidad y consumo SQL | Concurrencia multi-equipo, RLS |
| Terraform | Infraestructura y permisos | Backend remoto funcional en esta demo |
| SQL | DDL, COPY, Spectrum, reconciliación | Ejecución contra una cuenta real |

## Flujo de un batch

```text
1. Operador sube orders_*.jsonl a s3://<raw>/orders/
2. Workflow Glue (on-demand)
   ├── bronze: lee JSON con schema, agrega metadata, escribe Parquet
   │           y manda JSON corrupto a cuarentena
   ├── trigger condicional: solo si bronze SUCCEEDED
   ├── silver: normaliza, castea, deduplica, valida y separa
   │           silver válido / quarantine con motivos
   ├── trigger condicional: solo si silver SUCCEEDED
   └── gold: agrega pedidos facturables por fecha/categoría/moneda
3. Crawlers (manuales o schedule opcional) actualizan el catálogo
4. psql:
   COPY silver y cuarentena -> staging
   INSERT ... SELECT -> fact_orders, daily_sales
   checks -> check_results
   Spectrum -> external schema gold
   reconciliación -> reconciliation_results
```

## Contratos de datos

### Invariantes de silver

- Una fila por `order_id`.
- `order_ts` y `updated_at` en UTC, con `updated_at >= order_ts`.
- `quantity` entero en `[1, 1000]`.
- `unit_price` decimal positivo, máximo 100.000,00 por unidad.
- `status` en `{paid, shipped, delivered, cancelled, pending}`.
- `category` en un conjunto cerrado; `currency` en `{USD, EUR}`.
- Cualquier violación va a cuarentena con `_errors`; no se descarta silenciosamente.

### Invariantes de gold

- Solo estados facturables: `paid`, `shipped`, `delivered`.
- `order_count` es `COUNT(DISTINCT order_id)`.
- `gross_revenue_cents = Σ(quantity × unit_price_cents)`.
- El ticket medio se redondea una sola vez al final.
- La suma de gold debe igualar la suma facturable de silver (checks local y SQL).

### Contrato con Redshift

`COPY ... FORMAT AS PARQUET` inserta por posición. Por eso:

- `atlas_staging.orders` tiene el mismo número y orden de columnas que el select Parquet silver.
- `atlas_staging.quarantine_orders` tiene el mismo número y orden que el Parquet de cuarentena silver.
- No se usa lista de columnas en COPY (limitación de formatos columnares).
- Los timestamps se tratan como UTC; Redshift los almacena como `TIMESTAMP`.

## Idempotencia y recuperación

- **Diseño actual:** full refresh. Los jobs escriben con `overwrite` sobre prefijos completos; los bookmarks de Glue están deshabilitados explícitamente (`job-bookmark-disable`). Repetir un batch reemplaza capas, no duplica.
- **Ventaja:** recuperación simple y resultados deterministas para el dataset demo.
- **Limitación:** no escala a volúmenes grandes ni a cargas incrementales; un fallo a mitad de gold deja las capas anteriores consistentes, pero no hay transacción entre S3 y Redshift.
- **COPY:** trunca staging y recarga; si falla, la tabla puede quedar vacía o parcial (COPY no es transaccional con TRUNCATE). Para producción, cargar a una tabla staging alternativa y hacer swap, o usar transacciones.
- **Quality/reconciliation:** idempotentes por `run_id`; se borra el run anterior antes de insertar.
- **Reintentos:** los jobs Glue tienen `max_retries=0` y `max_concurrent_runs=1` para no solapar ejecuciones. El operador reintenta el workflow completo.
- **Cuarentena:** un aumento anómalo debe alertar; el dataset sintético incluye defectos para que la cuarentena no sea código muerto.

## Red y acceso

- VPC con 3 subredes privadas en 3 AZ, sin IGW/NAT.
- S3 gateway endpoint con policy limitada a los buckets del proyecto; el tráfico de COPY/Spectrum va por la red privada de AWS.
- Security group de Redshift: entrada 5439 desde el CIDR de la VPC; salida 443/53. No hay endpoint público.
- El acceso de analistas requiere VPN, bastion o cliente dentro de la VPC. Esto es intencional y se documenta como costo/operación.

## Observabilidad

Implementado en HCL:

- CloudWatch Logs por job Glue, retención 14 días; logs continuos y métricas Glue habilitadas.
- Redshift audit logs `connectionlog` y `useractivitylog` (si `enable_redshift_audit_logs=true`).
- S3 server access logs en bucket dedicado.
- Resultados de calidad/reconciliación en tablas consultables.

No implementado:

- Alarmas CloudWatch, SNS, dashboards, presupuesto con alertas y tracing.
- Métricas de negocio (pedidos por minuto, revenue) más allá de las tablas.

## Decisiones y trade-offs

| Decisión | Motivo | Coste/riesgo |
|----------|--------|--------------|
| Serverless | Menos operación, escala por RPU | Precio por hora activa; requiere 3 AZ |
| Full refresh | Simplicidad e idempotencia | No incremental |
| Sin NAT | Menos costo y superficie | Solo S3/red privada; operación vía VPN/bastion |
| SSE-KMS | Demuestra CMK y rotación | ~USD 1/mes y policy KMS extra |
| Crawler separado | Catálogo sin dar escritura al job | Un paso operativo más |
| psql variables | Evita hardcodear rol/URI | Depende de ejecución con psql |
| Backend local | Demo sin cuenta | State no cifrado, no colaborativo |

## Futuro razonable

- Backend S3+DynamoDB, state cifrado y CI con `plan` aprobado.
- Ingesta incremental con particiones por fecha, bookmarks o tabla de control.
- MERGE en Redshift y tabla de auditoría de batches.
- Lake Formation, RLS, masking y clasificación de PII.
- Glue Data Quality o Great Expectations con bloqueo del workflow ante FAIL.
- Alarmas de cuarentena, costo y frescura.
- Pruebas de integración en una cuenta sandbox con LocalStack para S3/Glue (Redshift no está soportado por LocalStack de forma completa).
