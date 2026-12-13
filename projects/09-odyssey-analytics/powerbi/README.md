# ODYSSEY · Power BI

## Contenido

| Archivo | Descripción |
|---|---|
| `measures.dax` | Medidas DAX documentadas (ventas, margen, time intelligence, marts) |
| `theme.json` | Tema de color y estilos para Power BI Desktop |
| `model.md` | Modelo estrella, relaciones, importación, RLS y totales de control |
| `exports/*.csv` | Export real de los marts de DuckDB (generado por `make export`) |
| `exports/manifest.json` | Filas, columnas, bytes y SHA-256 de cada export |

## Inicio rápido

```bash
cd projects/09-odyssey-analytics
make build      # construye y testea dbt en DuckDB
make export     # regenera powerbi/exports/*.csv desde los marts
```

Abre Power BI Desktop y sigue `model.md`. Aplica `theme.json` y crea las medidas
de `measures.dax`.

## Limitación de formato

**No se puede generar un `.pbix` en este entorno.** Power BI Desktop es una
aplicación GUI de Windows y el `.pbix` es un contenedor binario propietario. Por
eso el entregable es reproducible: CSV reales + DAX + tema + modelo documentado.
No hay capturas simuladas ni afirmaciones de que el `.pbix` exista.

## Actualización

- **Ahora:** importación de CSV en modo Import; actualización manual al
  regenerar exports.
- **Producción:** conecta Power BI a BigQuery en modo Import y programa la
  actualización diaria después de dbt + scheduled query. Evita DirectQuery para
  este volumen: cada interacción consumiría bytes y añadiría latencia.
- Para publicar con refresh programado desde archivos locales hace falta un
  gateway; para BigQuery, usa el conector nativo y credenciales de servicio.
