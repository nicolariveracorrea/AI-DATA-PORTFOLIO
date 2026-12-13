# Modelo estrella · Power BI

> **No se incluye `.pbix`.** Power BI Desktop no se puede ejecutar en este
> entorno Linux/CLI; además el formato binario no se genera de forma fiable sin
> la aplicación. Se entregan los CSV reales exportados, las medidas DAX, el
> tema y estas instrucciones para construirlo en Power BI Desktop.

## Diagrama

```mermaid
erDiagram
    DimCustomers ||--o{ FctVentas : customer_key
    DimProducts  ||--o{ FctVentas : product_key
    DimDates     ||--o{ FctVentas : order_date
    FctVentas {
        string order_line_id PK
        string order_id
        date order_date
        int customer_key FK
        int product_key FK
        decimal net_amount
        decimal gross_margin
    }
    MartIngresos {
        string ingresos_key PK
        string year_month
        string channel
        decimal net_revenue
        decimal total_revenue
    }
    MartRentabilidad {
        string rentabilidad_key PK
        string year_month
        string category
        decimal gross_margin
    }
```

`MartIngresos` y `MartRentabilidad` son agregados mensuales **independientes**.
No se relacionan con `FctVentas` ni con `DimDates`: unirlos multiplicaría filas
y rompería la inteligencia de tiempo. Se usan en páginas mensuales separadas.

## Tablas y granularidad

| Tabla | Filas exportadas | Grano | Uso |
|---|---:|---|---|
| `DimCustomers` | 1.000 | cliente | Segmentación, RLS, cobertura |
| `DimProducts` | 250 | producto | Categoría, subcategoría, coste |
| `DimDates` | 1.096 | día (2024-01-01 a 2026-12-31) | Tabla de fechas marcada |
| `FctVentas` | 11.616 | línea de pedido completado | Métricas flexibles |
| `MartIngresos` | 108 | mes × canal | Ingresos, envío, AOV |
| `MartRentabilidad` | 180 | mes × categoría | Margen, ranking, mix |

Hechos: 5.693 pedidos, 922 clientes con compra, 11.616 líneas. El rango de
ventas va de 2024-01-01 a 2026-12-10.

## Relaciones

| Desde | Hacia | Cardinalidad | Dirección | Activa |
|---|---|---|---|---|
| `FctVentas[customer_key]` | `DimCustomers[customer_key]` | * → 1 | Única | Sí |
| `FctVentas[product_key]` | `DimProducts[product_key]` | * → 1 | Única | Sí |
| `FctVentas[order_date]` | `DimDates[date_day]` | * → 1 | Única | Sí |

- `DimDates` debe marcarse como **Mark as date table** usando `date_day`.
- Ocultar en la vista de informe: `customer_key`, `product_key`, `date_key`,
  `order_line_id` y las claves naturales (`customer_id`, `product_id`).
- Ordenar `DimDates[year_month]` por `month_start_date`; `month_name` y
  `month_short` por `month`; `FctVentas[channel]` no necesita orden explícito.
- Formato: importes `€ #.##0,00`; porcentajes `0,0%`; unidades y pedidos enteros.

## Importación paso a paso

1. Ejecuta `make export` (ya ejecutado; los CSV están en `powerbi/exports/`).
2. Power BI Desktop → **Get data → Text/CSV** para cada archivo:
   `DimCustomers.csv`, `DimProducts.csv`, `DimDates.csv`, `FctVentas.csv`,
   `MartIngresos.csv`, `MartRentabilidad.csv`.
3. En Power Query, renombra cada consulta con el nombre de la tabla y asigna
   tipos:
   - IDs y claves naturales: texto.
   - `*_key`, `date_key`, cantidades y rankings: número entero.
   - Fechas: Date; importes y porcentajes: Decimal number.
   - `is_active`, `is_weekend`: True/False.
4. **Close & Apply** y crea las tres relaciones de la tabla anterior.
5. Marca `DimDates` como tabla de fechas con `date_day`.
6. Aplica `powerbi/theme.json`: **View → Themes → Browse for themes**.
7. Crea un grupo/tabla de medidas y pega las medidas de `measures.dax` en sus
   tablas hogar:
   - `FctVentas`: ventas, tickets, time intelligence, rankings.
   - `DimCustomers`: clientes, activos, tasa de compra.
   - `MartIngresos`: total facturado, envío, MoM.
   - `MartRentabilidad`: margen, mix y ranking mensual.
8. Aplica formato y oculta columnas técnicas.
9. Valida contra los totales de control (abajo).
10. Guarda el `.pbix` localmente. No se versiona en este repositorio.

## Totales de control

Tras importar, estos valores deben cuadrar (calculados sobre los CSV reales):

| Métrica | Valor |
|---|---:|
| Ingresos netos (`SUM(FctVentas[net_amount])`) | 4.050.717,66 € |
| IVA | 850.651,53 € |
| COGS | 2.330.511,48 € |
| Margen bruto | 1.720.206,18 € |
| Margen % | 42,47 % |
| Pedidos | 5.693 |
| Clientes con compra | 922 |
| Líneas | 11.616 |
| Total facturado (`SUM(MartIngresos[total_revenue])`) | 4.903.201,14 € |
| Envío | 1.831,95 € |

`MartIngresos[customers]` suma 5.463 porque cuenta clientes únicos por mes y
canal; no es el total de clientes distintos del período (922). No sumes esa
columna para reportar clientes.

## Seguridad (RLS)

Roles sugeridos en Power BI Desktop (**Modeling → Manage roles**):

```dax
// Rol: España
FctVentas[country] = "ES"
DimCustomers[country] = "ES"

// Rol: LATAM
FctVentas[country] IN { "MX", "AR", "CO", "CL", "PE" }
DimCustomers[country] IN { "MX", "AR", "CO", "CL", "PE" }

// Rol: Finance (sin filtro)
```

Limitación honesta: `MartIngresos` y `MartRentabilidad` son agregados globales
sin país, así que **RLS no puede filtrarlos por región**. Restringe esas páginas
a Finanzas mediante una audiencia/app separada o elimínalas del informe
regional. No presentes el agregado global como si estuviera protegido.

## Páginas sugeridas

1. **Executive:** ingresos netos, margen %, pedidos, ticket medio, YoY, tendencia
   mensual (`FctVentas` + `DimDates`).
2. **Ingresos:** `MartIngresos` por canal y mes, envío, MoM, AOV.
3. **Rentabilidad:** `MartRentabilidad` por categoría/mes, margen %, ranking,
   contribución al mix.
4. **Clientes:** segmento, país, clientes con compra vs registrados, tasa de
   compra, ingresos por cliente.
5. **Calidad:** comparación de totales entre `FctVentas` y marts (fila de
   control).

## Límites del modelo

- El margen usa **coste estándar actual**, no coste histórico por fecha.
- Solo pedidos `completed`: no se netean devoluciones ni se incluyen pendientes.
- El envío se agrega a nivel de pedido en `MartIngresos`; no está prorrateado
  por línea en `FctVentas`.
- Una sola moneda (EUR); no hay conversión FX.
- 2026 está incompleto (hasta el 10 de diciembre).
- Los nombres, emails y direcciones son ficticios; `email` es PII y debe
  tratarse con policy tags/RLS en producción.
