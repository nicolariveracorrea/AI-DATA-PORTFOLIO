# Terraform ATLAS

Infraestructura modular para S3 → Glue → Redshift Serverless. Provider AWS `~> 5.80`; el lock generado usa `5.100.0`. Terraform validado con `1.9.8`.

> **No se ejecutó `plan` ni `apply`.** No hay credenciales AWS en este entorno y no se creó ningún recurso. `terraform validate` es la única verificación Terraform realizada.

## Estructura

```text
terraform/
├── versions.tf            # Terraform >= 1.6, AWS ~> 5.80
├── backend.tf             # local + ejemplo comentado S3/DynamoDB
├── providers.tf           # provider, default_tags, caller identity, partition
├── locals.tf              # nombres, prefijos, tags, databases
├── variables.tf           # validaciones de entrada
├── main.tf                # composición de módulos
├── outputs.tf             # buckets, roles, jobs, endpoint, URIs
├── environments/dev.tfvars
├── terraform.tfvars.example
└── modules/
    ├── s3/                # buckets, KMS, policies, lifecycle, logs
    ├── network/           # VPC, 3 subredes, endpoint S3, SG
    ├── iam/               # roles/policies Glue job, crawler, Redshift
    ├── glue/              # DBs, crawlers, jobs, security config, workflow
    └── redshift/          # namespace/workgroup Serverless
```

## Backend

Se usa backend **local** para que la demo no dependa de una cuenta:

```hcl
terraform {
  backend "local" {
    path = "terraform.tfstate"
  }
}
```

`terraform.tfstate` y `.terraform/` están ignorados por git. El state local **no está cifrado ni lockeado**: no usarlo en equipo ni CI. El bloque de migración a S3+DynamoDB está comentado en `backend.tf`; al activarlo, inicializar con `terraform init -migrate-state`.

## Validación sin credenciales

```bash
terraform init -backend=false -input=false
terraform fmt -check -recursive
terraform validate
```

En el entorno de desarrollo se usó:

```bash
TF=/tmp/opencode/terraform make fmt-check
TF=/tmp/opencode/terraform make validate
# Success! The configuration is valid.
```

Alternativa con Docker (no ejecutada aquí; el daemon requería `newgrp docker`):

```bash
docker run --rm -v "$PWD/terraform:/workspace" -w /workspace \
  hashicorp/terraform:1.9.8 init -backend=false -input=false
docker run --rm -v "$PWD/terraform:/workspace" -w /workspace \
  hashicorp/terraform:1.9.8 validate
```

`validate` no consulta AWS, no comprueba permisos efectivos, cuotas, AMIs, disponibilidad de Redshift Serverless ni que la región tenga 3 AZ. Un plan/apply real requiere credenciales.

## Uso previsto (no ejecutado)

```bash
terraform init
terraform plan -var-file=environments/dev.tfvars -out=atlas.tfplan
terraform apply atlas.tfplan
```

Revisar antes del apply:

- Nombres de buckets derivados de cuenta/región; deben ser únicos.
- La región debe tener 3 AZ para Redshift Serverless.
- El rol de Redshift usa trust en `redshift.amazonaws.com`; verificar en una cuenta sandbox.
- `create_kms_key=true` añade una CMK (~USD 1/mes). Para SSE-S3: `create_kms_key=false` y `kms_key_arn=null`.
- `force_destroy=false` evita borrar buckets con datos.
- El workflow es on-demand; los crawlers no tienen cron salvo `crawler_schedule`.

## Variables principales

| Variable | Default | Nota |
|----------|---------|------|
| `project_name` | `atlas` | 3–16 chars, minúsculas |
| `environment` | `dev` | dev/staging/prod |
| `aws_region` | `us-east-1` | requiere ≥3 AZ |
| `vpc_cidr` | `10.40.0.0/16` | genera 3 /20 privadas |
| `create_kms_key` | `true` | false + key ARN null ⇒ SSE-S3 |
| `raw_retention_days` | `365` | lifecycle raw/orders |
| `glue_worker_type` | `G.1X` | 2 workers por defecto |
| `crawler_schedule` | `""` | vacío = on-demand |
| `enable_workflow` | `true` | triggers bronze→silver→gold |
| `redshift_base_capacity` | `8` | mínimo |
| `redshift_max_capacity` | `32` | techo de costo |
| `enable_redshift_audit_logs` | `true` | CloudWatch Logs |
| `force_destroy` | `false` | peligroso en producción |

Los outputs incluyen nombres de buckets, ARNs de roles, nombres de jobs/crawlers, endpoint/puerto de Redshift, URI de COPY y base Glue para Spectrum. La contraseña administrada nunca se emite.

## Módulos y dependencias

```text
s3 ─────────────┬──> network (endpoint S3 policy por bucket)
                ├──> iam (ARNs de bucket y KMS)
                └──> glue (buckets, scripts, rol de job/crawler)
network ────────┴──> redshift (subredes privadas y SG)
iam ────────────────> glue, redshift (roles)
```

## Notas de implementación

- Los scripts Glue se suben con `aws_s3_object` y `filemd5`; el job depende de la subida. `--extra-py-files` incluye `atlas_core.py` y `spark_pipeline.py`.
- CloudWatch log group por job, retención 14 días, logs continuos.
- El bucket de access logs usa SSE-S3: S3 server access logging no admite SSE-KMS en el bucket destino. Raw y curated sí usan la CMK.
- La trust policy del rol de Redshift incluye `redshift.amazonaws.com` y `redshift-serverless.amazonaws.com`, requisito documentado de Redshift Serverless.
- Glue security configuration usa SSE-KMS si hay CMK; si no, SSE-S3. CloudWatch y bookmarks encryption están en `DISABLED` porque no se habilita bookmarks.
- Los crawlers usan el rol de crawler, separado del rol de job. El job no escribe catálogo.
- Redshift Serverless: `manage_admin_password`, `require_ssl`, `enhanced_vpc_routing`, sin acceso público, auditoría opcional. No hay cluster provisionado; es una elección de costo/operación. El rol de Redshift tiene lectura del catálogo silver y gold porque COPY de Parquet usa Spectrum internamente.
- La CMK de S3 usa la key policy por defecto del account root y permisos IAM por rol. Una producción debería endurecer la key policy.

## Qué no está verificado

- Plan/apply, creación real de buckets, KMS, IAM, Glue y Redshift.
- Trust de Redshift Serverless con el rol, permisos COPY/Spectrum y configuraciones de red.
- Cuotas, precios, disponibilidad regional y auto-pause de Serverless.
- Backend remoto, locking y cifrado de state.
