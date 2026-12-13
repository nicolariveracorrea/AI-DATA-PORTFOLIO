# SQL analítico

Los archivos `.sql` se ejecutan en el stage `sql` del pipeline, que registra
estas vistas temporales de Spark sobre los Parquet del warehouse:

| Vista | Ruta |
|-------|------|
| `silver_transactions` | `warehouse/silver/transactions` |
| `silver_quarantine` | `warehouse/silver/quarantine` |
| `gold_daily_branch_kpis` | `warehouse/gold/daily_branch_kpis` |
| `gold_customer_balance_daily` | `warehouse/gold/customer_balance_daily` |
| `gold_merchant_risk` | `warehouse/gold/merchant_risk` |

```bash
python -m aurora.pipeline --stage sql --warehouse data/warehouse
# o dentro de Docker:
docker run --rm aurora-lakehouse:local make analytics
```

Cada consulta imprime 10 filas y escribe su resultado (máximo 200 filas) como
CSV en `data/warehouse/analytics/<consulta>/`.

El dialecto es Spark SQL 3.5. Las consultas usan funciones disponibles también
en Athena/Trino (`date_trunc`, `date_sub`, `ROW_NUMBER`, `DENSE_RANK`,
`explode`) para poder trasladarlas al catálogo de Glue con cambios mínimos.
Las tablas de Athena se crearían con `aws/terraform` + crawlers; ver el README
principal para el alcance real de AWS.
