# Seguridad ATLAS

> Controles definidos en Terraform y SQL. **No fueron verificados contra AWS** porque no hay credenciales en este entorno. Un `terraform validate` correcto no demuestra que IAM, KMS o Redshift funcionen end-to-end.

## Activos y actores

Activos: datos de pedidos sintéticos, scripts Glue, catálogo, estado de Terraform, credenciales de administrador de Redshift y la propia cuenta AWS (costo/reputación).

Actores: operador de datos, analista de BI, job Glue, crawler, Redshift, servicios AWS y un atacante con acceso a la VPC o a credenciales.

## Modelo de amenazas y controles

| Amenaza | Control implementado | Residual |
|---------|----------------------|----------|
| Bucket público / enumeración | Block Public Access en 4 opciones, Object Ownership enforced, bucket policy TLS-only | Sin Object Lock ni auditoría de configuración continua |
| Datos en reposo legibles | SSE-KMS por defecto (o SSE-S3) en raw/curated, bucket key, CMK con rotación; logs en SSE-S3 (requisito de S3 access logging); Redshift siempre cifrado, CMK opcional | Key policy por defecto del account root; sin key policy restrictiva por rol |
| Credenciales en repo/state | No hay `.env` ni secretos; contraseña de Redshift administrada por AWS Secrets Manager; outputs solo ARN; `.gitignore` para state | State local sin cifrar; puede contener metadatos, no la contraseña administrada |
| Rol IAM demasiado amplio | 3 roles separados, policies por prefijo, catálogo y KMS; sin `Action:*` ni `Resource:*`; sin `iam:PassRole` | Sin `aws:SourceAccount` en trust policies; sin permission boundaries |
| Job comprometido escribe todo el bucket | Job solo escribe `_glue/tmp`, bronze, silver, gold y quarantine; no toca raw/orders ni catálogo | Puede sobrescribir capas derivadas (por diseño full refresh) |
| Crawler comprometido lee staging | Crawler solo lee raw orders, silver y gold; no quarantine ni bronze | Puede modificar tablas de sus 3 bases |
| Exfiltración desde Redshift | Subredes privadas, sin IP pública, SG solo VPC, enhanced VPC routing, endpoint S3 restringido | El acceso de analistas requiere VPN/bastion; no hay PrivateLink/Redshift Data API |
| Redshift accede a buckets ajenos | Rol con `s3:GetObject` solo silver/gold/quarantine y `ListBucket` del bucket curado; endpoint policy adicional por bucket | El bucket logs/raw queda fuera del rol de Redshift |
| SQL injection / URI maliciosa | psql variables citadas; sin concatenación de entrada de usuario; rol y URI vienen del operador/terraform | El operador con acceso SQL puede ejecutar COPY a URI que conozca; no hay allowlist en SQL |
| Tránsito inseguro | Bucket policy `aws:SecureTransport=false` deny; Redshift `require_ssl`; acceso SQL dentro de VPC | No hay TLS mutuo; el cliente sigue siendo responsable |
| Fuga de PII | Dataset sintético, `customer_id` pseudónimo, sin nombres/email/tarjeta | En datos reales faltan masking, tokenización, RLS y retención legal |
| Abuso de costo | `max_capacity=32`, base 8, sin NAT, lifecycle, logs con retención, workflow on-demand, crawlers sin cron | No hay AWS Budget/Alarmas; un error de ejecución puede consumir RPU |
| Supply chain | Provider AWS lockeado, requirements con versión, scripts versionados | No hay firma de scripts Glue ni SBOM/SCA en CI |
| Alteración del state | Backend local no compartido | No hay locking ni cifrado; migrar a S3+DynamoDB antes de equipo/CI |

## IAM en detalle

### Glue job role

- `s3:ListBucket`/`GetBucketLocation` en raw y curated.
- Lectura de `raw/orders/*`, `raw/_glue/scripts/*`, `raw/_glue/lib/*`.
- Lectura/escritura/borrado solo en `raw/_glue/tmp/*`, `curated/bronze/*`, `silver/*`, `gold/*`, `quarantine/*`.
- KMS `Decrypt`, `GenerateDataKey`, `DescribeKey` con `kms:ViaService=s3.<region>.amazonaws.com`.
- Logs solo en `/aws-glue/*`.
- No escribe el Glue Data Catalog: los crawlers son los únicos que catalogan.

### Glue crawler role

- Lee los tres targets (raw orders, silver, gold) y lista buckets.
- Gestiona tablas/particiones de las tres bases; no toca analytics de Redshift.
- KMS solo descifrado.
- Logs en `/aws-glue/*`.

### Redshift role

- `s3:GetObject` en silver/gold/quarantine; `ListBucket` del bucket curado.
- Glue Catalog de solo lectura para las bases silver y gold (COPY Parquet usa Spectrum internamente; gold alimenta el external schema).
- KMS descifrado con condición de servicio S3.
- Confianza en `redshift.amazonaws.com` y `redshift-serverless.amazonaws.com` (ambos exigidos por Redshift Serverless). El namespace lo usa como `default_iam_role_arn` y en `iam_roles`.

## Red

```text
VPC 10.40.0.0/16
├── private-1 10.40.0.0/20   AZ 1
├── private-2 10.40.16.0/20  AZ 2
├── private-3 10.40.32.0/20  AZ 3
├── route table -> S3 gateway endpoint (policy por bucket)
├── sin IGW, sin NAT
└── SG Redshift: ingress 5439 desde VPC; egress 443/53
```

El egress 443 a `0.0.0.0/0` del SG no otorga Internet por sí solo: la tabla de rutas no tiene NAT/IGW. El tráfico a S3 sale por el gateway endpoint; el resto queda limitado a la VPC. Se documenta para que no se confunda con una ruta pública.

## Secretos

- No hay claves en Terraform, SQL, tests ni README.
- `manage_admin_password=true`: AWS crea y rota la contraseña en Secrets Manager. El output expone solo el ARN del secreto.
- Para conectarse: recuperar credenciales temporales con `aws redshift-serverless get-credentials` y exportar `PGPASSWORD` en el entorno; no usar `psql -W` con la contraseña en historial ni pegarla en un issue.
- El state local puede contener atributos derivados; no se versiona. Migrar a backend cifrado y restringir su bucket.

## Datos y cumplimiento

- Datos 100 % sintéticos y reproducibles (seed 20261212).
- `customer_id` es un identificador pseudónimo, no una persona real.
- La cuarentena conserva extractos de datos inválidos; en producción habría que aplicar retención y acceso restringido.
- No se implementaron: clasificación automática, enmascaramiento, RLS, borrado por titular, residencia de datos ni cifrado a nivel de columna.
- Antes de usar datos reales: añadir Lake Formation/RLS, tokenización de customer, minimización, retención y revisión legal.

## Recomendaciones antes de un apply real

1. Migrar el backend a S3+DynamoDB con cifrado y locking.
2. Añadir `aws:SourceAccount`/condiciones a las trust policies y permission boundaries.
3. Restringir la key policy KMS a los roles concretos y separar claves por capa.
4. Habilitar CloudTrail, GuardDuty, AWS Config, VPC Flow Logs y Budgets con alertas.
5. Revisar el bucket policy de access logs en una cuenta real; la condición `aws:SourceArn` debe coincidir con los buckets de origen.
6. Probar IAM con `iam-policy-simulator` o un plan/apply en sandbox; `validate` no simula permisos.
7. Ejecutar SQL en una base no productiva y revisar el plan de COPY/Spectrum.
8. Firmar/versionar scripts Glue y escanear dependencias.
9. Añadir RLS, masking y retención si entran datos personales.
10. Documentar el acceso de analistas (VPN/bastion/PrivateLink) y su MFA.
