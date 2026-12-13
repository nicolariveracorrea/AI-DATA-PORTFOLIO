# Runbook ATLAS

> **Estado:** este runbook **no se ejecutó contra AWS**. El entorno de desarrollo no tiene credenciales ni Redshift. Los comandos son el procedimiento previsto; no hay outputs reales que copiar. Los pasos locales sí se validaron (`make test`, `make local-demo`, `terraform validate`).

## 0. Preflight

Herramientas:

```bash
aws --version
terraform version       # se validó con 1.9.8
python3 --version       # 3.10+; 3.14 en el entorno de validación
psql --version
jq --version
```

Identidad y región:

```bash
aws sts get-caller-identity
aws configure get region
aws ec2 describe-availability-zones --region us-east-1 \
  --query 'AvailabilityZones[?State==`available`].ZoneName' --output text
```

Verificar que la región tiene al menos 3 AZ y que Redshift Serverless está disponible. Revisar cuotas de RPU y Glue.

## 1. Validación local (ejecutada)

```bash
make venv
make test
make local-demo

# Con Terraform en PATH, o TF=/ruta/terraform:
make fmt-check
make validate
```

Resultado esperado: 72 passed, 1 skipped (Spark), y `Success! The configuration is valid.`

## 2. Plan y apply (no ejecutado)

```bash
cd terraform
terraform init
terraform plan -var-file=environments/dev.tfvars -out=atlas.tfplan
# Revisar: buckets, roles, VPC, Redshift privado, coste.
terraform apply atlas.tfplan
```

El backend local escribe `terraform/terraform.tfstate`. Para trabajo real, migrar primero a S3+DynamoDB (bloque comentado en `backend.tf`). No aplicar state local desde varias personas.

Salidas útiles:

```bash
terraform output
terraform output -raw s3_raw_bucket
terraform output -raw s3_curated_bucket
terraform output -raw glue_workflow_name
terraform output -raw redshift_endpoint
terraform output -raw redshift_iam_role_arn
terraform output -raw redshift_copy_s3_uri
terraform output -raw redshift_quarantine_s3_uri
terraform output -raw redshift_spectrum_glue_database
```

## 3. Cargar datos

```bash
RAW_BUCKET=$(terraform output -raw s3_raw_bucket)
aws s3 cp data/raw/ "s3://${RAW_BUCKET}/orders/" --recursive --exclude '*' --include '*.jsonl'
aws s3 ls "s3://${RAW_BUCKET}/orders/"
```

Los scripts Glue ya se suben con Terraform (`aws_s3_object`). Verificar:

```bash
aws s3 ls "s3://${RAW_BUCKET}/_glue/scripts/"
```

## 4. Ejecutar el workflow Glue

```bash
WORKFLOW=$(terraform output -raw glue_workflow_name)
RUN_ID=$(aws glue start-workflow-run --name "$WORKFLOW" --query RunId --output text)
aws glue get-workflow-run --name "$WORKFLOW" --run-id "$RUN_ID"
```

Monitorear jobs:

```bash
aws glue get-job-runs --job-name atlas-dev-bronze --max-results 5
aws glue get-job-runs --job-name atlas-dev-silver --max-results 5
aws glue get-job-runs --job-name atlas-dev-gold --max-results 5
```

Criterio: los tres terminan `SUCCEEDED`; un fallo detiene los triggers condicionales. Revisar `/aws-glue/jobs/<job>` en CloudWatch. Los logs imprimen `*_metrics` en JSON.

## 5. Crawlers y catálogo

```bash
terraform output -json glue_crawler_names
for crawler in $(terraform output -json glue_crawler_names | jq -r '.[]'); do
  aws glue start-crawler --name "$crawler"
done

aws glue get-crawler --name atlas-dev-gold-crawler \
  --query 'Crawler.State' --output text
aws glue get-tables --database-name atlas_dev_gold
```

Esperar `READY` antes de Spectrum. Si el crawler gold no ve `daily_sales`, revisar que el job gold haya escrito `s3://<curated>/gold/daily_sales/order_date=.../`.

## 6. Conectar a Redshift (privado)

El endpoint no es público. Usar VPN, bastion o un cliente dentro de la VPC.

```bash
WG=$(terraform output -raw redshift_workgroup_name)
ENDPOINT=$(terraform output -raw redshift_endpoint)
PORT=$(terraform output -raw redshift_port)
DB=$(terraform output -raw redshift_database_name)
USER=$(terraform output -raw redshift_admin_username)

# Credenciales temporales; no imprimir ni guardar en el repo.
CREDS=$(aws redshift-serverless get-credentials \
  --workgroup-name "$WG" --db-name "$DB" --output json)
export PGPASSWORD
PGPASSWORD=$(printf '%s' "$CREDS" | jq -r '.dbPassword')
psql -h "$ENDPOINT" -p "$PORT" -U "$USER" -d "$DB" -c 'SELECT current_user, current_database();'
unset PGPASSWORD CREDS
```

Alternativa: Secrets Manager (`redshift_admin_secret_arn`). No pegar la contraseña en la línea de comandos.

## 7. SQL en orden

Definir variables una vez por sesión:

```bash
IAM_ROLE=$(terraform output -raw redshift_iam_role_arn)
SILVER_URI=$(terraform output -raw redshift_copy_s3_uri)
QUARANTINE_URI=$(terraform output -raw redshift_quarantine_s3_uri)
GLUE_DB=$(terraform output -raw redshift_spectrum_glue_database)
RUN_ID=$(date -u +%Y%m%dT%H%M%SZ)
```

### 7.1 Bootstrap (una vez)

```bash
psql ... -f redshift/ddl/01_schemas.sql
psql ... -f redshift/ddl/02_roles.sql
psql ... -f redshift/ddl/03_tables.sql
psql ... -f redshift/ddl/04_grants.sql
```

### 7.2 COPY y analytics

```bash
psql ... \
  -v iam_role="$IAM_ROLE" \
  -v silver_s3_uri="$SILVER_URI" \
  -v quarantine_s3_uri="$QUARANTINE_URI" \
  -f redshift/load/01_copy_silver.sql

psql ... -f redshift/load/02_build_analytics.sql
```

Si COPY falla con `S3ServiceException: Access Denied`, revisar: trust del rol, `s3:GetObject` del rol, KMS del bucket, URI y que Redshift tenga ruta al endpoint S3. Si el Parquet no coincide, comparar número, tipos y orden exactos de columnas; COPY desde Parquet inserta por posición y no admite lista de columnas.

### 7.3 Calidad

```bash
psql ... -v run_id="$RUN_ID" -f redshift/quality/01_quality_checks.sql
```

Esperado: `staging_has_rows`, unicidad, revenue, unidades y cuarentena en PASS; la ratio puede ser WARN por los defectos sintéticos.

### 7.4 Spectrum

```bash
psql ... -v iam_role="$IAM_ROLE" -v glue_database="$GLUE_DB" \
  -f redshift/spectrum/01_external_schema.sql
```

Debe devolver filas de `atlas_spectrum.daily_sales`. Si falla, el crawler gold no terminó o el rol no puede leer el catálogo/S3.

### 7.5 Reconciliación

```bash
psql ... -v run_id="$RUN_ID" \
  -f redshift/reconciliation/01_reconcile_lake_vs_warehouse.sql
```

Criterio: `rows_failed=0`. Cualquier diferencia > USD 0.01 o partición ausente es `FAIL`.

### 7.6 Consultas de consumo

```bash
psql ... -f redshift/queries/01_analytics_examples.sql
```

## 8. Backfill / re-ejecución

El diseño es **full refresh**. Para reprocesar:

1. Reemplazar los archivos raw (o restaurar una versión anterior).
2. Ejecutar de nuevo el workflow completo.
3. Repetir COPY/build/quality/reconciliation con un `run_id` nuevo.
4. Verificar que no haya duplicados: staging y fact se truncan; silver se reescribe.

No ejecutar jobs individuales en paralelo: `max_concurrent_runs=1` y los triggers asumen orden.

## 9. Teardown

Los buckets tienen versioning. `aws s3 rm --recursive` solo crea delete markers y **no deja el bucket vacío**. Antes de destruir hay que borrar también todas las versiones y delete markers, o usar `force_destroy=true` en un entorno efímero (Terraform intenta eliminar todas las versiones), revisando el plan.

```bash
# Opción recomendada para una demo: aplicar con force_destroy=true y luego destroy.
terraform apply -var-file=environments/dev.tfvars -var='force_destroy=true'
terraform destroy -var-file=environments/dev.tfvars -var='force_destroy=true'
```

Si se prefiere borrado manual, listar versiones con `aws s3api list-object-versions --bucket <bucket>` y eliminarlas explícitamente. No usar `force_destroy` en producción sin backup.

## 10. Troubleshooting

| Síntoma | Causa probable | Acción |
|---------|----------------|--------|
| `Backend initialization required` | Cambió backend o se usó `-backend=false` | `terraform init -reconfigure` |
| Plan falla por credenciales | Sin perfil/SSO | `aws sts get-caller-identity`; configurar perfil |
| Menos de 3 AZ | Región no apta | Cambiar `aws_region` o usar otra región |
| Glue `ModuleNotFoundError: atlas_core` | Falta `--extra-py-files` o script no subido | Revisar args y `s3://raw/_glue/scripts/` |
| Glue no lee raw | `RAW_PREFIX`/bucket mal o IAM | Revisar args del job y policy del rol |
| COPY Access Denied | Rol, trust, KMS o URI | Probar `aws s3 cp` con el rol/credenciales de prueba y revisar policy |
| COPY column mismatch | Parquet distinto del DDL | Comparar esquema Spark y `staging.orders` |
| Spectrum no encuentra tabla | Crawler gold no ejecutado | Correr crawler y revisar `atlas_dev_gold` |
| Reconciliación FAIL por fila ausente | Partición no escrita/crawleada o cast de fecha | Revisar `order_date` y `gold/daily_sales/` |
| Redshift inaccesible | Es privado, sin VPN/bastion | Usar cliente en VPC; no abrir el SG a Internet |
| Coste alto | RPU o Spectrum sin filtros | Bajar max_capacity, filtrar particiones, revisar logs |

## 11. Evidencia de este entorno

Ejecutado:

- `make fmt-check` (Terraform 1.9.8).
- `make validate` → `Success! The configuration is valid.` con AWS provider 5.100.0.
- `make test` → 72 passed, 1 skipped.
- `make local-demo` → pipeline puro y checks (WARN de ratio de cuarentena).

No ejecutado: `terraform plan`, `apply`, `destroy`, jobs/crawlers AWS, COPY, Spectrum, consultas Redshift, PySpark. No hay contenedores levantados por este proyecto.
