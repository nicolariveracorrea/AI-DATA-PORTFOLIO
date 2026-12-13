# Dataset y modelo — evidencia

## Dataset sintético

Generado con `src/sentinel/generate.py`, seed **42**, 30.000 filas y tasa objetivo 1,8 %. Resultado real: **543 fraudes (1,81 %)**.

| Campo | Valor |
|---|---|
| Filas | 30.000 |
| Fraudes | 543 |
| Tasa de fraude | 0,018100 |
| Inicio | `2025-01-01T00:03:59+00:00` |
| Fin | `2025-12-31T23:51:54+00:00` |
| Clientes sintéticos | 1.500 |
| Seed | 42 |

Diseño relevante:

- 30 % de las transacciones son *follow-ups* de otra transacción del mismo cliente dentro de 3 horas, para que la velocidad no sea casi constante.
- `velocity_24h` se calcula de forma causal sobre la ventana previa de 24 horas; el evento actual no se cuenta.
- La etiqueta se genera con un modelo logístico latente sobre importe, hora nocturna, canal, categoría, riesgo de dispositivo, velocidad y cruce de frontera, más ruido.
- No se usan IDs ni información futura como features.

### Archivos y hashes

| Archivo | Bytes | SHA-256 |
|---|---:|---|
| `data/transactions.csv` | 2.672.298 | `7214d8632fc210d322cf3fbcc147a4cf4cb93e3cb96f7c6887b4866e1b9c2e4b` |
| `data/transactions.parquet` | 800.344 | `a34ccc654e8e587264acbe0c81f879841c12a6cd40bde23e2c304bf7d351f96d` |
| `data/dataset_manifest.json` | 586 | contiene conteos, fechas, columnas y ambos hashes |

Comando de regeneración:

```bash
PYTHONPATH=src python -m sentinel.generate \
  --rows 30000 --seed 42 --target-fraud-rate 0.018 --output-dir data
```

Con las versiones fijadas, el CSV es reproducible byte a byte. El hash de Parquet puede depender de la versión de `pyarrow`; el manifest registra el hash del artefacto incluido.

## Split temporal

Split cronológico **70/15/15**, sin transacciones del mismo timestamp en dos conjuntos.

| Split | Filas | Fraudes | Tasa | Inicio | Fin |
|---|---:|---:|---:|---|---|
| Train | 21.000 | 388 | 1,8476 % | 2025-01-01 | 2025-09-13 |
| Validación | 4.500 | 71 | 1,5778 % | 2025-09-13 | 2025-11-06 |
| Test | 4.500 | 84 | 1,8667 % | 2025-11-06 | 2025-12-31 |

El vocabulario one-hot se ajusta solo con train. El umbral se elige en validación. Test se usa únicamente para el reporte final.

## Entrenamiento

| Parámetro | Valor |
|---|---|
| Algoritmo | XGBoost 2.0.3 |
| Python | 3.11.18 |
| `objective` | `binary:logistic` |
| `eval_metric` | `aucpr` |
| Rondas | 350 |
| `max_depth` | 4 |
| `eta` | 0.05 |
| `subsample` | 0.8 |
| `colsample_bytree` | 0.8 |
| `min_child_weight` | 2 |
| `tree_method` | `hist` |
| `scale_pos_weight` | 53,123711 |
| Seed | 42 |
| `nthread` | 4 |

`scale_pos_weight = 20.612 negativos / 388 positivos = 53,123711`. No se usa accuracy como métrica principal.

## Umbral por costo

- Falso positivo: **USD 15** de revisión.
- Falso negativo: importe de la transacción, capado a **USD 5.000**.
- El umbral se elige minimizando el costo esperado en validación.
- Predicción positiva: `score >= threshold`.
- Se evalúan todos los umbrales candidatos, agrupando scores empatados.

| Criterio | Umbral | Resultado |
|---|---:|---|
| Costo mínimo (elegido) | **0.634112** | costo validación USD 10.241,03 |
| F1 máximo (referencia) | 0.886153 | F1 validación 0.290909 |
| Default | 0.500000 | — |

## Métricas de test (4.500 filas, 84 fraudes)

| Métrica | Umbral elegido 0.634112 | Umbral 0.500000 |
|---|---:|---:|
| ROC-AUC | 0.932459 | 0.932459 |
| PR-AUC | 0.383009 | 0.383009 |
| Brier | 0.055342 | 0.055342 |
| Precision | 0.201389 | 0.160950 |
| Recall | 0.690476 | 0.726190 |
| F1 | 0.311828 | 0.263499 |
| Alertas | 288 | 379 |
| Tasa de alertas | 6,40 % | 8,42 % |
| TP | 58 | 61 |
| FP | 230 | 318 |
| TN | 4.186 | 4.098 |
| FN | 26 | 23 |
| Costo esperado | USD 9.823,56 | USD 10.149,16 |

Impacto del umbral: **USD 325,60 ahorrados (3,21 %)** y **91 alertas menos** respecto del default 0,5. La precision lift es **10,79×** sobre la prevalencia de test.

Métricas de validación en el umbral elegido, para trazabilidad: ROC-AUC 0.886364, PR-AUC 0.256888, precision 0.131757, recall 0.549296, F1 0.212534, 296 alertas, costo USD 10.241,03.

> Los scores **no están calibrados**. El modelo produce un ranking y el umbral se elige por costo. No deben interpretarse como probabilidad real de fraude.

## Artefacto

| Archivo | Bytes | Detalle |
|---|---:|---|
| `models/sentinel_fraud.json` | 649.868 | Booster XGBoost en JSON |
| `models/model_metadata.json` | 7.130 | Features, splits, métricas, umbral, costo, versiones, importancias y hashes |

- `model_version`: **`sentinel-xgb-a601f1ea4b85`**.
- SHA-256 del modelo: **`a601f1ea4b85912832d09aa24020e0faaee84029e5f30d6ef3d55f46bbfedf5b`**.
- `trained_at`: `2026-12-12T23:48:25+00:00`.
- La carga verifica el checksum del modelo contra la metadata; un artefacto corrupto se rechaza con `ModelLoadError`.
- La metadata incluye `probability_calibration: "none; scores are ranking inputs and the decision threshold is tuned separately"`.

### Importancia por ganancia (top 5)

1. `channel__pos`
2. `is_night`
3. `log_amount`
4. `amount`
5. `merchant_category__gift_cards`

La lista completa está en `models/model_metadata.json`.

## Limitaciones de esta evidencia

- Dataset y etiquetas sintéticos; los patrones fueron diseñados, no descubiertos de fraude real.
- No hay validación temporal externa ni backtesting con datos de producción.
- No se midió drift ni estabilidad del modelo.
- El umbral depende de supuestos de costo; cambiarlos exige recalcularlo.
- La API recibe `velocity_24h` del cliente; un sistema real debe calcularla server-side.
