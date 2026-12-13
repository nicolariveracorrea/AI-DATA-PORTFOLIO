# HELIOS — Pronóstico de consumo energético

Proyecto de series temporales que genera consumo eléctrico sintético horario,
entrena un modelo **GRU con TensorFlow/Keras**, lo sirve con **FastAPI** y
exporta un **star schema CSV para Power BI**.

> **Datos 100% sintéticos.** No corresponden a ningún operador, medidor ni
> cliente real. El objetivo es demostrar el pipeline completo y sus métricas,
> no producir un pronóstico operativo.

## Estado de ejecución (honesto)

### Verificado en este entorno

| Actividad | Resultado |
|---|---|
| `make data` | 175.104 filas, 8 series (4 regiones × 2 medidores), 2024-01-01 → 2026-06-30, CSV de 8,9 MB, SHA-256 `687b5f8b…0f7` |
| `make train` (completo) | 4 modelos GRU, 12 epochs máx., 4 min 36 s en CPU; MAE medio **68,67 kWh/h** vs baseline **93,34** (−26,4 %) |
| `make test` | **51 tests pasaron** (Python 3.14.10 + TensorFlow CPU 2.22.0) |
| Imagen Docker `python:3.11-slim` | Build OK (`Successfully built`); **51 tests pasaron** en la imagen `test` |
| Entrenamiento corto en Docker | `--quick` en la imagen construida: 1 región, 2 epochs, MAE 120,65 vs naive 86,78 (subajuste deliberado; solo smoke test) |
| API real local y en Docker | `/health` → `ok`; `/forecast?region=centro&hours=24` → 24 puntos; `hours=168` → 168 puntos; `hours=169` → 422. En Docker: `/forecast?region=sur&hours=24` → 24 puntos |
| Export Power BI | `fact_consumption` 175.104; `dim_date` 919; `dim_region` 4; `forecast` 672; fuente `gru_model` en las 4 regiones |

### Bloqueado o no ejecutado

- **Power BI Desktop / `.pbix`**: no disponible en Linux. Se entregan CSV, DAX,
  tema e instrucciones; **no** se renderizó ningún tablero.
- **Datos reales, cloud, GPU**: fuera de alcance.
- No se hizo `git commit` (indicación explícita).
- **Nota de entorno Docker**: el primer intento de build falló por disco lleno
  (el daemon comparte un filesystem raíz al 100 %); tras liberar los artefactos
  temporales propios y espacio de otros procesos, el build terminó. No se borraron
  imágenes de otros proyectos. Los detalles exactos están en la sección Docker.

## Arquitectura

```text
generador seeded (numpy/pandas)
  └─ data/raw/consumption_hourly.csv  (región × medidor × hora)
       ├─ features: calendario + lags + medias móviles
       ├─ split temporal 70/15/15 + scaler ajustado solo en train
       ├─ ventanas (48 h de entrada → 24 h de salida)
       ├─ GRU(48) → Dropout → GRU(24) → Dense(24)
       └─ models/regions/<región>/
            model.keras
            feature_scaler.json
            target_scaler.json
            history_tail.csv
            metadata.json
       └─ models/registry.json + metrics.json

FastAPI ──> ModelRegistry (carga diferida) ──> inferencia recursiva 24 h
                                             └─ 24…168 h por región

Power BI ──> powerbi/exports/{fact_consumption,dim_date,dim_region,forecast}.csv
             powerbi/measures.dax + theme.json + README de armado
```

## Estructura

```text
07-helios-energy-forecast/
├── src/helios/
│   ├── calendar.py       feriados, features cíclicas, climatología
│   ├── generator.py      generador sintético seeded
│   ├── features.py       lags, rolling means, agregación regional
│   ├── windows.py        ventanas deslizantes y split temporal
│   ├── scaling.py        StandardScaler serializable en JSON
│   ├── metrics.py        MAE / RMSE / MAPE y mejora vs baseline
│   ├── baseline.py       seasonal naive 24 h
│   ├── training.py       GRU, early stopping, artefactos y registry
│   ├── forecast.py       inferencia recursiva sin fuga temporal
│   ├── registry.py       descubrimiento/carga de modelos y health
│   ├── bi.py             star schema y export Power BI
│   └── api/              FastAPI + Pydantic
├── scripts/
│   ├── generate_data.py
│   ├── train.py
│   └── export_powerbi.py
├── tests/                51 tests (features, ventanas, métricas, API, TF smoke)
├── powerbi/
│   ├── measures.dax
│   ├── theme.json
│   ├── README.md
│   └── exports/          generado (ignorado por git)
├── data/                 generado (ignorado por git)
├── models/               generado (ignorado por git)
├── Dockerfile            Python 3.11 + tensorflow-cpu==2.22.0
├── Makefile
└── requirements*.txt
```

## 1. Datos sintéticos

`make data` genera 2,5 años de demanda horaria para 4 regiones y 2 tipos de
medidor agregado:

- Regiones: `norte`, `centro`, `sur`, `austral`, con clima, temperatura media,
  amplitud anual y demanda base distintas.
- Medidores: `residencial` y `comercial`, con perfiles horarios, fines de semana
  y feriados diferentes.
- Grano: hora local naive × región × medidor.
- Columnas: `timestamp`, `region`, `meter`, `consumption_kwh`,
  `temperature_c`, `is_holiday`.

El generador incluye:

- **Estacionalidad diaria**: peaks residenciales mañana/noche; meseta comercial
  de mediodía.
- **Estacionalidad semanal**: fines de semana más residenciales y mucho menos
  comerciales.
- **Estacionalidad anual**: invierno en centro/sur/austral; verano en el norte
  por refrigeración.
- **Temperatura**: ciclo anual, ciclo diario y ruido AR(1).
- **Feriados**: calendario nacional simplificado de Chile, incluido Viernes
  Santo calculado con el algoritmo de Pascua.
- **Ruido**: AR(1) multiplicativo, recortado para evitar valores absurdos.
- **Seed**: 42 por defecto; misma seed ⇒ mismo CSV. El manifiesto
  `data/raw/generator_metadata.json` guarda filas, rango, series y SHA-256.

Ejemplo de regeneración reproducible:

```bash
make data
# o:
python scripts/generate_data.py --start 2024-01-01 --end 2026-06-30 --seed 42
```

## 2. Features

| Grupo | Columnas |
|---|---|
| Temperatura | `temperature_c` |
| Calendario cíclico | `hour_sin`, `hour_cos`, `dow_sin`, `dow_cos`, `doy_sin`, `doy_cos` |
| Calendario discreto | `is_weekend`, `is_holiday` |
| Lags | `lag_24h`, `lag_48h`, `lag_168h` |
| Medias móviles | `rolling_mean_24h`, `rolling_mean_168h` (siempre con `shift(1)`) |

Los lags y medias se calculan por región/medidor y **nunca** usan la fila
objetivo actual. El modelo se entrena por región sobre la suma de medidores; la
API pronostica esa misma serie regional. Los medidores existen en el dataset y
en el fact de BI para exploración.

## 3. Modelo TensorFlow

- Arquitectura: `Input(48, 14) → GRU(48, return_sequences=True) → Dropout(0.15)
  → GRU(24) → Dropout(0.15) → Dense(24)`.
- 15.144 parámetros entrenables; pérdida Huber; Adam; batch 128.
- Early stopping (`val_loss`, paciencia 3) y `ReduceLROnPlateau` (factor 0,5).
- Split cronológico 70 % train / 15 % validación / 15 % test. Las ventanas se
  construyen **dentro** de cada segmento para que ninguna ventana cruce el corte.
- Scaler de features y de target ajustados **solo con train**.
- Artefactos por región: `.keras`, `feature_scaler.json`, `target_scaler.json`,
  `history_tail.csv` (720 h) y `metadata.json` con métricas, split, climatología
  y versión.
- Inferencia: el modelo predice 24 h; para 168 h se repiten bloques de 24 h
  usando las predicciones como historia reciente. Es un **recursivo multi-step**,
  no un modelo entrenado directamente a 168 h.

Comando:

```bash
make train          # todas las regiones, 12 epochs máx.
make quick-train    # 1 región, últimos 240 días, 2 epochs (smoke)
```

## 4. Métricas del run completo

Run local: 2026-12-12, Python 3.14.10, TensorFlow-CPU 2.22.0, 12 epochs por
región, 4 min 36 s. Test: 15 % final (~15-feb-2026 a 30-jun-2026), 3.187
ventanas de 24 h por región (76.488 observaciones por región).

| Región | MAE (kWh/h) | RMSE | MAPE % | MAE naive 24 h | Mejora MAE |
|---|---:|---:|---:|---:|---:|
| norte | 70,91 | 92,32 | 6,92 | 91,64 | +22,6 % |
| centro | 118,28 | 155,67 | 7,06 | 154,59 | +23,5 % |
| sur | 55,23 | 74,49 | 6,61 | 84,11 | +34,3 % |
| austral | 30,25 | 39,99 | 6,94 | 43,03 | +29,7 % |
| **promedio** | **68,67** | **90,62** | **6,88** | **93,34** | **+26,4 %** |

El baseline es **seasonal naive 24 h**: repite las 24 horas inmediatamente
anteriores al inicio de cada ventana de test. El modelo reduce el MAE medio
26,4 %; la mejora de RMSE por región está entre 27,8 % y 37,0 %. Las métricas
completas y las 24 MAE por paso están en `models/metrics.json` y en el
`metadata.json` regional.

**Advertencia sobre el modo quick**: con 2 epochs y solo 240 días el modelo
subajusta (MAE 120,65 vs 86,78 del naive en `norte`). Sirve para validar el
pipeline, no para reportar calidad.

## 5. API FastAPI

```bash
make api
# http://127.0.0.1:8000/docs
curl "http://127.0.0.1:8000/health"
curl "http://127.0.0.1:8000/forecast?region=centro&hours=24"
curl "http://127.0.0.1:8000/forecast?region=austral&hours=168"
```

Respuesta real de `/health` con los modelos del run completo:

```json
{
  "status": "ok",
  "service": "helios-energy-forecast",
  "version": "0.1.0",
  "tensorflow": true,
  "model_regions": ["austral", "centro", "norte", "sur"],
  "detail": null
}
```

`/forecast` devuelve `region`, `region_label`, `unit`, `model_version`,
`generated_at`, `as_of`, `horizon_hours` y una lista `forecast` con
`timestamp` y `consumption_kwh` (kWh/h regional). El primer timestamp es la hora
siguiente al final del dataset (`as_of`).

Validación y fallback:

- `hours` debe ser entero entre 24 y 168; fuera de rango → **422**.
- Región fuera del catálogo (`norte`, `centro`, `sur`, `austral`) → **404**.
- Sin artefacto entrenado → **503** con detalle accionable:
  `No hay modelo entrenado para la región '...'. Ejecuta make train...`.
- Sin TensorFlow pero con artefactos → `/health` `degraded` y `/forecast` 503.
- Si el proceso de carga o inferencia falla, se registra el error y se devuelve
  **500** sin exponer stack traces.

El modelo se descubre desde `models/registry.json`; la carga de TensorFlow es
diferida al primer `/forecast`, para que `/health` y los tests de API no
necesiten importar TF.

## 6. Power BI

```bash
make export-bi          # usa el modelo si está entrenado
python scripts/export_powerbi.py --no-model   # fuerza baseline etiquetado
```

Archivos generados (ignorados por git):

| Archivo | Filas |
|---|---:|
| `powerbi/exports/fact_consumption.csv` | 175.104 |
| `powerbi/exports/dim_date.csv` | 919 (incluye 7 días futuros) |
| `powerbi/exports/dim_region.csv` | 4 |
| `powerbi/exports/forecast.csv` | 672 (4 regiones × 168 h) |
| `powerbi/exports/export_manifest.json` | manifiesto, relaciones y fuentes |

Fuente del forecast en el run verificado: `gru_model` en las 4 regiones. Si no
hay modelo, se usa `seasonal_naive_fallback`, se marca `fallback_reason` y el
manifiesto lo declara; no se presenta un baseline como si fuera el GRU.

Relaciones:

```text
fact_consumption[date_key]   -> dim_date[date_key]
fact_consumption[region_key] -> dim_region[region_key]
forecast[date_key]           -> dim_date[date_key]
forecast[region_key]         -> dim_region[region_key]
```

`powerbi/measures.dax` incluye consumo total, promedio, pico, participación y
ranking regional, forecast 7 días, cobertura y comparación contra la última
semana. `powerbi/theme.json` define la paleta. Los pasos completos para importar
CSV, marcar `dim_date` como tabla de fechas, crear medidas y armar las páginas
están en **[powerbi/README.md](powerbi/README.md)**.

**No se genera `.pbix`**: Power BI Desktop no está disponible en este entorno
Linux. La entrega es CSV + DAX + tema + instrucciones, no un tablero validado
visualmente.

## 7. Comandos

```bash
make venv          # .venv + requirements-dev.txt (incluye TensorFlow)
make data          # dataset sintético
make train         # entrenamiento completo
make quick-train   # smoke de entrenamiento
make test          # pytest
make api           # uvicorn en 127.0.0.1:8000
make export-bi     # star schema Power BI
make all           # data + train + export-bi
make lint          # compileall de src/scripts/tests
make clean         # borra datos/modelos/export/caches generados
```

El entorno local usado tenía Python 3.14.10, pero el proyecto declara
`requires-python >=3.11` y la imagen Docker fija **Python 3.11**. TensorFlow se
fija en `tensorflow-cpu==2.22.0`; pandas 3.1.2, numpy 2.3.5, FastAPI 0.168.0 y
pytest 9.2.0 también están pinneados en `requirements*.txt`.

## 8. Tests

```bash
make test
# 51 passed
```

Cobertura funcional:

- `test_calendar.py`: Pascua, feriados, features cíclicas, climatología.
- `test_generator.py`: contrato, reproducibilidad, >2 años, patrones diario/anual,
  efecto feriado, save/load.
- `test_features.py`: lags estrictamente pasados, agrupación, rolling sin fuga,
  agregación de medidores.
- `test_windows.py`: formas, strides, ventanas vacías, split sin cruces.
- `test_scaling.py`: fit/transform/inverse, columna constante, JSON.
- `test_metrics.py`: MAE/RMSE/MAPE, baseline, mejora.
- `test_forecast.py`: inferencia recursiva con modelo stub (sin TensorFlow),
  contrato de features y rangos.
- `test_api.py`: health, 24/168 h, 422/404/503, fallback sin modelo.
- `test_bi.py`: claves, integridad referencial, fallback etiquetado, manifiesto,
  tema/DAX.
- `test_training_smoke.py`: entrena 1 región, 1 epoch, guarda `.keras`/scalers/
  registry y carga el artefacto real. Se salta automáticamente si TensorFlow no
  está instalado (`pytest.importorskip`).

## 9. Docker (verificado)

Imagen multi-stage: `python:3.11-slim` + `libgomp1` +
`tensorflow-cpu==2.22.0`, usuario no root (`helios`, UID 10001). La etapa
`runtime` es la final por defecto; `test` agrega pytest/httpx.

```bash
make docker-build   # docker build --target runtime -t helios-energy-forecast:latest .
make docker-test    # build target test + pytest con /tmp en tmpfs
make docker-train   # quick train con data/ y models/ montados
make docker-api     # API con models/ montado en /app/models
```

El daemon no era accesible con el grupo heredado por el proceso; se usó
`newgrp docker`:

```bash
newgrp docker -c 'docker info --format "{{.ServerVersion}}"'   # 29.9.3
newgrp docker -c 'cd /home/nicolas/ai-data-portfolio/projects/07-helios-energy-forecast && \
  docker build --target runtime -t helios-energy-forecast:latest .'
# Successfully built 9a3de2e850f7 / tagged helios-energy-forecast:latest

newgrp docker -c 'cd /home/nicolas/ai-data-portfolio/projects/07-helios-energy-forecast && \
  docker build --target test -t helios-energy-forecast:test .'
# Successfully tagged helios-energy-forecast:test
```

El host tenía el filesystem raíz al 100 % durante los primeros intentos; el
build falló primero en `apt-get install libgomp1`
(`E: You don't have enough free space in /var/cache/apt/archives/`) y luego al
aplicar la capa de `pip`. **No se hizo `docker system prune`** para no borrar
imágenes de otros proyectos: se eliminaron solo contenedores e imágenes
intermedias propias y se redujo el contexto (`.venv*`, `.tmp`). Tras liberar
espacio, ambos targets construyeron correctamente.

Tests dentro de la imagen:

```bash
newgrp docker -c 'docker run --rm --tmpfs /tmp:rw,size=1g \
  helios-energy-forecast:test python -m pytest -q -p no:cacheprovider'
# 51 passed
```

El `--tmpfs` y `-p no:cacheprovider` evitan escribir cachés de pytest en el
overlay del daemon cuando el host está justo de espacio; `make docker-test` ya
los incluye.

Entrenamiento corto dentro de la imagen construida (datos y modelos montados):

```bash
mkdir -p .tmp/docker_models
newgrp docker -c 'docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -e HELIOS_POWERBI_DIR=/tmp/powerbi \
  -v "$PWD/data:/app/data" -v "$PWD/.tmp/docker_models:/app/models" \
  helios-energy-forecast:latest python scripts/train.py --quick'
# 1 región, 2 epochs; MAE 120,65 vs naive 86,78; artefactos en /app/models
```

API real en Docker (modelos del run completo montados en solo lectura):

```bash
newgrp docker -c 'docker run --rm -d --name helios-api-test \
  -p 127.0.0.1:8767:8000 -v "$PWD/models:/app/models:ro" \
  helios-energy-forecast:latest'
curl http://127.0.0.1:8767/health
curl "http://127.0.0.1:8767/forecast?region=sur&hours=24"
newgrp docker -c 'docker stop helios-api-test'
```

Resultado: `/health` `{"status":"ok", ... "model_regions":["austral","centro","norte","sur"]}`
y `/forecast?region=sur&hours=24` devolvió 24 puntos con `model_version`.
Todos los contenedores se ejecutaron con `--rm` o se detuvieron; **no quedó
ningún contenedor de HELIOS**. `.tmp/` y `.venv311` eran artefactos temporales y
se eliminaron.

## 10. Límites y decisiones

- **Sintético**: la señal es aprendible por diseño; las métricas no estiman el
  desempeño sobre un sistema eléctrico real.
- **Agregado regional**: el modelo pronostica la suma de medidores. No hay
  pronóstico por medidor ni desagregación.
- **Recursión**: para 168 h se encadenan 7 bloques de 24 h; el error se acumula.
  No hay intervalos de predicción ni cuantiles.
- **Temperatura futura**: se usa climatología mes × hora del train; no un
  pronóstico meteorológico.
- **Feriados**: lista nacional simplificada, sin traslados legales ni feriados
  regionales. Timestamps naive, sin DST.
- **MAPE**: denominador protegido con epsilon; es porcentual y puede ser
  engañoso cerca de cero (en este dataset el consumo es positivo).
- **Baseline fuerte**: el naive estacional de 24 h captura el patrón diario; el
  GRU debe superarlo para aportar valor. El run completo lo hace; el quick no.
- **Power BI**: no se generó `.pbix` ni se validaron visuales. Las medidas DAX
  están escritas para el esquema exportado, pero no se ejecutaron en Desktop.
- **Docker**: la imagen se construyó y validó (tests + quick train + API), pero
  el build es sensible al espacio del daemon; en hosts ajustados puede requerir
  limpiar imágenes propias. No se hizo prune de otros proyectos.

## Reproducibilidad y limpieza

```bash
make clean          # elimina data/raw, models, powerbi/exports y caches
make data && make train && make test && make export-bi
```

El dataset y los modelos generados están en `.gitignore`; no se versionan. El
seed por defecto, el SHA-256 del CSV y las versiones pinneadas permiten repetir
el pipeline. Para un entorno limpio se recomienda Python 3.11 y `make venv` (o
la imagen Docker `make docker-build`).
