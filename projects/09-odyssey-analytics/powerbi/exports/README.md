# Exports para Power BI

Archivos generados por `scripts/export_marts.py` desde
`odyssey/target/odyssey.duckdb` (target dbt `dev`). **No editar a mano**: se
sobrescriben en cada `make export`.

| Archivo | Grano | Filas |
|---|---|---:|
| `DimCustomers.csv` | cliente | 1.000 |
| `DimProducts.csv` | producto | 250 |
| `DimDates.csv` | día | 1.096 |
| `FctVentas.csv` | línea de pedido | 11.616 |
| `MartIngresos.csv` | mes × canal | 108 |
| `MartRentabilidad.csv` | mes × categoría | 180 |

`manifest.json` incluye fecha UTC de generación, tabla origen, número de filas y
columnas, tamaño y SHA-256. Los CSV usan UTF-8 con BOM para conservar acentos en
Excel/Power BI; los importes están en EUR y las fechas en ISO 8601.
