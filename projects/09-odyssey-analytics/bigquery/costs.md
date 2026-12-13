# Costos BigQuery · ODYSSEY

> **Estado:** documento de diseño y estimación. **No se ejecutó nada en GCP**
> (sin proyecto ni credenciales). Las tarifas son supuestos de referencia en
> USD para la región `US`; confirma la tarifa vigente antes de presupuestar.

## Supuestos de precio

| Concepto | Supuesto | Nota |
|---|---:|---|
| On-demand queries | 6,25 USD / TiB escaneado | 1 TiB = 1024 GiB; se factura por bytes procesados con mínimo de 10 MB por query |
| Almacenamiento activo | 0,02 USD / GiB-mes | Datos modificados en los últimos 90 días |
| Almacenamiento long-term | 0,01 USD / GiB-mes | Particiones sin modificaciones durante 90 días |
| Streaming / BI Engine | No incluido | BI Engine y reservas se cotizan aparte |

Fuente a verificar: `https://cloud.google.com/bigquery/pricing`. Los importes
de este documento sirven para comparar órdenes de magnitud, no como factura.

## Tamaño del dataset demo

Datos sintéticos: 1.000 clientes, 250 productos, 6.500 pedidos, 13.266 líneas,
1.096 fechas. `fct_ventas` contiene 11.616 líneas de pedidos completados.

| Tabla | Filas | Bytes lógicos estimados |
|---|---:|---:|
| `odyssey_raw.order_lines` | 13.266 | < 5 MB |
| `odyssey_marts.fct_ventas` | 11.616 | < 5 MB |
| `mart_ingresos` + `mart_rentabilidad` | 288 | < 1 MB |
| Dimensiones | 2.346 | < 1 MB |
| **Total** | ~27.500 | **< 20 MB** |

El dataset demo es demasiado pequeño para generar un costo relevante: almacenar
20 MB cuesta ~0,0004 USD/mes. El ejercicio de costos tiene sentido al escalar.

## Escenarios mensuales

Fórmula de consultas: `TiB escaneados × 6,25 USD`. Se asume que el particionado
y los filtros evitan leer todo el histórico.

| Escenario | Datos | Consultas/mes | Bytes/consulta | TiB/mes | Costo queries | Costo storage | Total aprox. |
|---|---:|---:|---:|---:|---:|---:|---:|
| Demo / Import diario | 20 MB | 300 | 10 MB (mínimo) | 0,0029 | 0,02 USD | < 0,01 USD | **< 0,05 USD** |
| Crecimiento 10× | 200 MB | 3.000 | 50 MB | 0,143 | 0,89 USD | 0,004 USD | **~0,90 USD** |
| Crecimiento 100× | 2 GB | 6.000 | 500 MB | 2,86 | 17,88 USD | 0,04 USD | **~17,92 USD** |
| Full scan 100× sin filtros | 2 GB | 6.000 | 2 GB | 11,72 | 73,24 USD | 0,04 USD | **~73,28 USD** |

La última fila muestra el riesgo real: en este escenario, escanear la tabla
completa en cada consulta multiplica el costo por ~4 respecto del escenario
filtrado (y mucho más si además se consulta con más frecuencia o se eliminan
los filtros de fecha por completo). Particionar por fecha y filtrar por rango
no es una optimización cosmética, es el control de costo principal.

Si el dashboard usa **Import mode** de Power BI (recomendado), BigQuery solo se
consulta en la actualización programada (1-2 veces/día) y el costo es cercano a
cero. Con **DirectQuery**, cada visual/interacción puede lanzar una consulta:
mide y pon límites antes de publicar.

## Controles implementados / previstos

1. **Particiones**: `fct_ventas` por `order_date`; marts por `month_start_date`;
   raw por `order_date`; `kpi_diario` por `report_date`.
2. **Clustering**: `fct_ventas` por `customer_key, product_key`; marts por
   `channel`/`category`; raw por claves de negocio.
3. **`require_partition_filter = TRUE`** en tablas grandes: una consulta sin
   filtro de fecha falla en vez de escanear todo.
4. **Retención**: raw con `partition_expiration_days = 1825` (5 años).
5. **Límite por query**: `maximum_bytes_billed` en el perfil dbt (1 GB por
   defecto, configurable con `BQ_MAX_BYTES_BILLED`) y en la scheduled query.
6. **Dry run** antes de cambios:
   ```bash
   bq query --use_legacy_sql=false --dry_run \
     'SELECT * FROM `odyssey_marts.fct_ventas` WHERE order_date >= "2026-01-01"'
   ```
7. **Auditoría de jobs**:
   ```sql
   SELECT
       creation_time,
       user_email,
       job_id,
       total_bytes_processed,
       total_bytes_billed,
       ROUND(total_bytes_billed / POW(1024, 4) * 6.25, 4) AS costo_estimado_usd
   FROM `region-us`.INFORMATION_SCHEMA.JOBS_BY_PROJECT
   WHERE creation_time >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 30 DAY)
   ORDER BY total_bytes_billed DESC
   LIMIT 20;
   ```
8. **Cuotas**: límite diario de bytes por proyecto/usuario y alertas de
   presupuesto en Cloud Billing. Una reserva de slots solo se justifica con
   carga predecible y concurrencia alta; para este volumen, on-demand es más
   barato.
9. **BI Engine** (opcional): acelera consultas pequeñas y concurrentes, pero se
   cobra por capacidad reservada. Con Import mode no es necesario.

## Decisión para este portfolio

La demo usa **DuckDB local** para que `make build` sea reproducible y gratis.
BigQuery queda como destino de producción documentado: DDL particionado,
políticas, scheduled query y perfil dbt con `maximum_bytes_billed`. No se
incluyen capturas ni resultados de GCP porque no se ejecutó.
