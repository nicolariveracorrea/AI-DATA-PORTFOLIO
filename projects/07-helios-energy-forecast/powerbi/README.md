# Power BI — HELIOS

Este directorio entrega los artefactos de BI que **sí** se pueden versionar y
revisar: CSV del star schema, medidas DAX, tema JSON e instrucciones. **No se
genera un archivo `.pbix`**: Power BI Desktop no está disponible en el entorno
Linux de este repositorio. El tablero debe abrirse y validarse visualmente en
Power BI Desktop (Windows).

## Archivos

| Archivo | Grano | Filas esperadas |
|---|---|---:|
| `exports/fact_consumption.csv` | hora × región × medidor | ~175.000 |
| `exports/dim_date.csv` | día (incluye 7 días futuros de forecast) | ~920 |
| `exports/dim_region.csv` | región | 4 |
| `exports/forecast.csv` | hora futura × región | 672 (4 × 168) |
| `exports/export_manifest.json` | manifiesto y linaje | — |
| `measures.dax` | medidas DAX | — |
| `theme.json` | tema de colores | — |

Genera/actualiza los CSV con:

```bash
make export-bi
# o sin cargar TensorFlow, usando baseline naive etiquetado:
python scripts/export_powerbi.py --no-model
```

El campo `forecast_source` indica `gru_model` o
`seasonal_naive_fallback`. Si no hay modelo, el export **no inventa** un modelo:
usa el baseline estacional y lo deja explícito, con el motivo en
`fallback_reason`.

## 1. Importar los CSV

1. Abre Power BI Desktop → **Inicio → Obtener datos → Texto/CSV**.
2. Importa los cuatro archivos de `powerbi/exports/` (o usa **Obtener datos →
   Carpeta** y combina).
3. Delimitador: coma. Codificación: UTF-8.
4. En **Transformar datos**, verifica tipos:
   - `fact_consumption[timestamp]`: Fecha/hora.
   - `fact_consumption[date_key]`, `forecast[date_key]`: Número entero.
   - `fact_consumption[consumption_kwh]`, `forecast[forecast_kwh]`: Número decimal.
   - `dim_date[date]`: Fecha (no texto).
   - `dim_region[latitude]`, `dim_region[longitude]`: Número decimal.
5. Cierra y aplica.

## 2. Relaciones (vista Modelo)

Crea relaciones **muchos a uno (\*:1)**, filtro en una sola dirección:

```text
fact_consumption[date_key]   -> dim_date[date_key]
fact_consumption[region_key] -> dim_region[region_key]
forecast[date_key]           -> dim_date[date_key]
forecast[region_key]         -> dim_region[region_key]
```

`dim_date` contiene tanto las fechas observadas como los 7 días futuros del
forecast, para que un gráfico de líneas pueda mostrar ambos horizontes.

Marca `dim_date` como **tabla de fechas** (Herramientas de tabla → Marcar como
tabla de fechas → `date`). Esto habilita `DATESINPERIOD` y la inteligencia
temporal usada por `measures.dax`.

## 3. Medidas DAX

Abre `measures.dax` y crea cada medida con **Modelado → Nueva medida** (o usa
la tabla de medidas que prefieras). El nombre a la izquierda del `=` es el
nombre visible. Las medidas usan los nombres exactos de tabla/columna del
export; si renombras tablas, actualiza las referencias.

Medidas incluidas:

- Consumo total, promedio horario, pico y horas con datos.
- Participación y ranking por región.
- Forecast 7 días, promedio, cobertura horaria y fuente.
- Comparación de magnitud contra los últimos 7 días observados.

Las métricas de calidad del modelo (**MAE, RMSE, MAPE y baseline naive**) no se
cargan en el star schema: están en `models/metrics.json`, generado por
`make train`. Se evita mostrar un MAPE de Power BI calculado entre fechas que no
se solapan.

## 4. Tema

**Vista → Temas → Examinar temas** y selecciona `theme.json`. Define una paleta
azul/energía y estilos base para tarjetas, gráficos y tablas.

## 5. Tablero sugerido (2–3 páginas)

### Página “Resumen”

- Tarjetas: `Consumo Total kWh`, `Pico Horario kWh`, `Forecast 7 Días kWh`,
  `Cobertura Forecast %`.
- Gráfico de líneas: `dim_date[date]` en eje, `Consumo Total kWh` en valores,
  filtrado a los últimos 30 días.
- Gráfico de líneas separado: `forecast[timestamp]` y `Forecast Promedio
  Horario kWh` para los próximos 7 días (o combina ambas tablas en Power Query
  si quieres una sola línea con un campo `tipo`).
- Barras: consumo por `dim_region[region_name]`.
- Tarjeta/segmentación: `Fuente Forecast`.

### Página “Detalle regional”

- Matriz: `dim_region[region_name]` × `fact_consumption[hour]`, valores
  `Consumo Promedio Horario kWh`; formato condicional de escala de color.
- Barras: ranking de regiones con `Ranking Región por Consumo`.
- Mapa: latitud/longitud de `dim_region`, tamaño por consumo. Si el mapa no
  está disponible, usa barras; no es un requisito del entregable.
- Línea: temperatura promedio y consumo para explorar sensibilidad.

### Página “Modelo y límites”

- Tarjetas: `Fuente Forecast`, `Horas Forecast`, `Cobertura Forecast %`.
- Texto con enlace a `models/metrics.json`, ventana de test y baseline.
- Aviso visible: datos sintéticos; no usar para operación real.

## 6. Límites y estado de ejecución

- No se generó `.pbix`, no se abrió Power BI Desktop y no se validaron visuales
  renderizados. La entrega es reproducible (CSV + DAX + tema + pasos).
- El star schema se genera desde datos sintéticos horarios; `month_name` y
  `day_name` están en español.
- El forecast usa 168 h futuras (7 días) y el modelo GRU se ejecuta de forma
  recursiva en bloques de 24 h. La incertidumbre no se exporta: no hay
  intervalos de predicción.
- Los feriados son una simplificación nacional; no reemplazan el calendario
  legal chileno.
