# Evidencias de ejecución

Estos archivos se copiaron de una corrida real de `make demo` el 2026-12-12.
Los datos completos están en `data/` y se regeneran con el generador seeded.

| Archivo | Origen |
|---------|--------|
| `run_summary.json` | `data/warehouse/_metadata/run_summary.json` |
| `silver_metrics.json` | `data/warehouse/_metadata/silver_metrics.json` |
| `gold_metrics.json` | `data/warehouse/_metadata/gold_metrics.json` |
| `pipeline_row_counts.csv` | resultado de `sql/05_pipeline_row_counts.sql` |
| `quarantine_breakdown.csv` | resultado de `sql/04_quality_quarantine_breakdown.sql` |

## Comandos y resultados

```text
docker build -t aurora-lakehouse:local .
  -> Successfully tagged aurora-lakehouse:local

docker run --rm ... aurora-lakehouse:local make lint
  -> All checks passed!
  -> 21 files already formatted
  -> [lint] OK

docker run --rm ... aurora-lakehouse:local make test
  -> 37 passed in 53.50s

docker run ... aurora-lakehouse:local make demo
  -> Generated 24960 raw rows
  -> [silver] 24000 valid, 480 quarantined, 480 duplicates removed
  -> [gold] {'daily_branch_kpis': 3046, 'customer_balance_daily': 21584, 'merchant_risk': 120}
  -> Analítica: 40 / 20 / 20 / 12 / 5 filas

terraform fmt -check -recursive aws/terraform
  -> sin salida (formato correcto)

terraform init -backend=false
  -> AWS provider v5.100.0 instalado
terraform validate
  -> Success! The configuration is valid.
```

## Alcance

- **Ejecutado:** generación, Spark local, Parquet, SQL, tests, lint, Docker,
  Terraform `fmt`/`init -backend=false`/`validate`.
- **No ejecutado:** AWS `plan`/`apply`, S3, Glue, Athena, crawlers, clúster
  Hadoop/HDFS.

La corrida de demo usó un volumen para `data/` y un `tmpfs` ejecutable para
`/tmp` porque el filesystem raíz del daemon Docker de este host estaba lleno.
Fue una limitación del host, no del proyecto.
