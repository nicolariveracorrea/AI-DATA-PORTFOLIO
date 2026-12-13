# Modelo de costos ATLAS

> **No es una factura.** Son estimaciones basadas en precios de lista de referencia (`us-east-1`) y supuestos de uso. No se ejecutó AWS Cost Explorer, Pricing Calculator ni un apply. Verificar precios vigentes y el consumo real antes de comprometer presupuesto.

## Precios unitarios usados

| Servicio | Supuesto |
|----------|----------|
| S3 Standard | USD 0.023/GB-mes |
| S3 Standard-IA | USD 0.0125/GB-mes |
| S3 Glacier Instant Retrieval | USD 0.004/GB-mes |
| KMS CMK | USD 1.00/clave-mes + requests |
| Glue G.1X | USD 0.44/DPU-hora (1 worker G.1X = 1 DPU) |
| Glue crawler | se factura por DPU-hora; se asume 2 DPU por crawler |
| Redshift Serverless | USD 0.375/RPU-hora; base 8 RPU |
| Redshift managed storage | USD 0.024/GB-mes |
| Redshift Spectrum | USD 5.00/TB escaneado |
| CloudWatch Logs | USD 0.50/GB ingerido + almacenamiento |
| VPC gateway endpoint S3 | sin cargo por hora/procesamiento |
| NAT Gateway | **no se crea**, evita ~USD 32/mes + datos |

## Fórmulas

```text
Glue jobs   = jobs × workers × horas_activas_día × 30 × USD 0.44
Crawlers    = crawlers × 2 DPU × horas_activas_día × 30 × USD 0.44
Redshift    = RPU_base × horas_activas_día × 30 × USD 0.375
S3          = GB_mes × precio_clase × mezcla_de_días
Spectrum    = TB_escaneados_mes × USD 5.00
```

## Escenario demo (30 min/día de Redshift, 10 min/día de Glue)

| Línea | Cálculo | USD/mes |
|-------|---------|---------|
| S3 (100 GB mezcla Standard/IA/Glacier) | 100 GB × ~0.02 + requests | 3.20 |
| KMS | 1 CMK | 1.00 |
| Glue jobs | 3 × 2 × (10/60) × 30 = 30 DPU-h × 0.44 | 13.20 |
| Glue crawlers | 3 × 2 × (5/60) × 30 = 15 DPU-h × 0.44 | 6.60 |
| Redshift Serverless | 8 × 0.5 h × 30 = 120 RPU-h × 0.375 | 45.00 |
| Redshift storage | 50 GB × 0.024 | 1.20 |
| CloudWatch Logs | ~1 GB ingerido + retención | 1.50 |
| Spectrum | 10 GB escaneados | 0.05 |
| Transferencia | mismo región, sin NAT | 0.00 |
| **Total** | | **≈ 71.75** |

## Escenario analítico (2 h/día de Redshift, 30 min/día de Glue)

| Línea | Cálculo | USD/mes |
|-------|---------|---------|
| S3 + requests | 100 GB | 3.20 |
| KMS | 1 CMK | 1.00 |
| Glue jobs | 3 × 2 × 0.5 × 30 = 90 DPU-h × 0.44 | 39.60 |
| Glue crawlers | 15 DPU-h | 6.60 |
| Redshift | 8 × 2 × 30 = 480 RPU-h × 0.375 | 180.00 |
| Redshift storage | 50 GB | 1.20 |
| CloudWatch Logs | ~2 GB | 2.50 |
| Spectrum | 50 GB | 0.25 |
| **Total** | | **≈ 234.35** |

## Escenario sin consultas / idle

Sin Glue jobs ni consultas activas, el costo fijo aproximado es:

- S3 (100 GB con lifecycle): ~USD 2–4.
- KMS: USD 1.
- Logs retenidos: ~USD 1.
- Redshift managed storage (si hay datos): ~USD 1.20.
- **Total: ~USD 5–8/mes**, sin asumir cómputo de Redshift Serverless.

Redshift Serverless se factura por capacidad mientras hay actividad; se asume que sin consultas no hay cómputo. Confirmar el comportamiento de auto-pause en la cuenta real.

## Riesgos de costo

1. **RPU:** subir `base_capacity` o `max_capacity` multiplica el costo por hora activa. El default 8/32 limita el techo, pero 8 RPU × 0.375 = USD 3/hora activa.
2. **Escaneo Spectrum:** una consulta sin filtros sobre TB de Parquet cuesta USD 5/TB. Mantener particiones por fecha y columnas proyectadas.
3. **Crawlers con frecuencia alta:** cada ejecución consume DPU. El default es sin schedule.
4. **Logs:** la auditoría de Redshift y los logs continuos de Glue pueden crecer; retención 14/90 días.
5. **Requests S3:** muchos objetos pequeños (un archivo por evento) encarecen LIST/GET. Compactar y particionar.
6. **Transferencia entre AZ:** clientes de BI fuera de la AZ de Redshift pueden generar cargos; el diseño asume acceso interno.
7. **Datos huérfanos:** `force_destroy=false` protege de borrados accidentales, pero los buckets siguen costando hasta vaciarlos.

## Controles incluidos

- Redshift base 8 / max 32; sin NAT; 3 subredes privadas.
- Workflow on-demand; crawlers sin cron por defecto.
- Lifecycle raw 30/90/365 días; curated 90/180 sin expiración; logs 90 días.
- Glue `G.1X` con 2 workers y timeout 30 min; `max_concurrent_runs=1`.
- CloudWatch retention 14 días para jobs; auditoría Redshift configurable (`enable_redshift_audit_logs`).
- Opción `create_kms_key=false` + `kms_key_arn=null` para SSE-S3 y evitar la CMK.
- Sin NAT Gateway ni VPC interface endpoints.

## Antes de producción

- Crear un AWS Budget con alcance de etiquetas del proyecto y alertas al 50/80/100 %. **No se incluyó** porque un budget de cuenta completa sería engañoso y no hay cuenta para probarlo.
- Añadir alarmas de duración de Glue, RPU y bytes escaneados.
- Revisar el precio de Redshift Serverless por región (varía).
- Decidir Reserved Nodes si el uso es predecible; Serverless suele ser más caro por hora a alta utilización.
- Medir compresión real de Parquet y tamaño de tabla antes de fijar capacidad.
