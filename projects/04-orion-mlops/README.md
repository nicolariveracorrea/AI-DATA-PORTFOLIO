# ORION — MLOps de scoring de churn

Plataforma ejecutable de ciclo de vida de un modelo: dataset sintético reproducible,
entrenamiento con scikit-learn, tracking y registro en MLflow, API FastAPI, imagen
Docker multi-stage, stack local con MLflow server + API, manifests de Kubernetes con
HPA y workflow de GitHub Actions.

> **Alcance honesto.** Todo lo local es ejecutable sin cloud. Los manifests de
> Kubernetes y el workflow de CI están escritos y validados estáticamente, pero **no
> se aplicaron a un cluster ni se ejecutaron en GitHub Actions**. El build de imágenes
> Docker y `make up` no pudieron completarse en este entorno por falta de espacio en
> la partición del daemon; el detalle exacto está en [Verificación](#verificación-en-este-entorno).

## Arquitectura

```text
                    ┌───────────────────────────────┐
                    │ data.py · seed 42 · 6000 filas│
                    │ target binario: churn         │
                    └───────────────┬───────────────┘
                                    │ CSV + SHA-256
                                    ▼
┌──────────────────────────────────────────────────────────────┐
│ train.py                                                     │
│  split 70/15/15 estratificado                               │
│  Pipeline sklearn: imputación + one-hot + HistGradientBoost  │
│  umbral elegido por F1 en validación (test intacto)          │
└───────────────┬──────────────────────────────┬───────────────┘
                │ params, métricas, artefactos │ model + metadata.json
                ▼                              ▼
┌──────────────────────────────┐      ┌────────────────────────┐
│ MLflow tracking              │      │ models/model           │
│ sqlite/file local o server   │      │ (formato MLflow +      │
│ puerto 5500 en Compose       │      │  metadata versionada)  │
│ registry: orion-churn        │      └───────────┬────────────┘
│ alias: champion              │                  │
└──────────────┬───────────────┘                  │
               │ models:/orion-churn@champion      │ ruta local
               ▼                                  ▼
        ┌──────────────────────────────────────────────┐
        │ FastAPI 8100                                 │
        │ /health  /ready  /model  /predict  /batch    │
        │ Pydantic estricto · auth Bearer opcional    │
        └───────────────────┬──────────────────────────┘
                            │
        ┌───────────────────┴──────────────────────────┐
        ▼                                              ▼
 Docker multi-stage (non-root)                Kubernetes (kustomize)
 MLflow server + API + trainer                Deployment/Service/HPA/PDB
```

El modelo se carga al arrancar desde una ruta local (`models/model`) o desde el
registry (`models:/orion-churn@champion`). Si falla la fuente primaria, la API puede
usar `FALLBACK_MODEL_URI`; si ambas fallan, arranca **degradada** y `/ready` responde
503, sin entrar en crash-loop.

## Estructura

```text
04-orion-mlops/
├── src/orion/
│   ├── config.py          # Settings inmutables y defaults locales
│   ├── data.py            # generador seeded, hash, perfil
│   ├── features.py        # contrato de 12 features + pipeline
│   ├── evaluation.py      # umbral, métricas, ROC/PR, confusión
│   ├── training.py        # splits, entrenamiento, importancia
│   ├── tracking.py        # MLflow, artifacts, registry, metadata
│   ├── train.py           # CLI de entrenamiento
│   ├── serving.py         # carga local/registry y validación del bundle
│   ├── schemas.py         # contratos Pydantic
│   └── api.py             # FastAPI
├── tests/                 # 50 tests, incluido MLflow + registry real
├── docker/mlflow.Dockerfile
├── Dockerfile
├── docker-compose.yml
├── k8s/
│   ├── kustomization.yaml
│   └── base/              # namespace, configmap, deployment, service, HPA, PDB
├── ci/github-actions.yml  # copiar a .github/workflows/orion.yml en el monorepo
├── scripts/               # payload de ejemplo y smoke HTTP
├── Makefile
├── requirements*.txt      # versiones exactas
└── README.md
```

## Dataset y modelo

Dataset **100% sintético**, sin PII, generado con `numpy.random.default_rng(seed)`.
12 features de entrada:

| Tipo | Variables |
|---|---|
| Numéricas | `tenure_months`, `monthly_spend`, `support_tickets_90d`, `late_payments_12m`, `credit_score`, `utilization_ratio`, `age`, `app_logins_30d` |
| Categóricas | `contract_type`, `payment_method`, `region` |
| Booleana | `has_discount` |

El target `churn` se genera con una logística latente + ruido, con tasa base ~23,7 %.
Se inyectan nulos controlados (3 % en `credit_score`, 2 % en utilización, 1,5 % en
logins y 0,4 % en región) para probar imputación real. `customer_id` es un identificador
sintético y **no entra al modelo**.

Pipeline:

1. Numéricas: mediana + indicador de faltante + `StandardScaler`.
2. Categóricas: moda + `OneHotEncoder(handle_unknown="ignore")`.
3. Booleana: imputación de moda.
4. Default: `HistGradientBoostingClassifier` con `class_weight="balanced"`,
   early stopping y seed fija. Alternativas: `--model-kind logistic` y
   `--model-kind random-forest`.
5. El umbral operativo maximiza F1 **en validación**; test no se usa para tunear.
6. El test set se reporta con ese umbral y se registra en MLflow.

Split 70/15/15; para 6000 filas: 4199 / 901 / 900.

### Métricas de la ejecución de evidencia

Seed 42, 6000 filas, `hist-gradient`, umbral **0,6474**:

| Split | ROC AUC | PR AUC | Precision | Recall | F1 |
|---|---|---|---|---|---|
| Train | 0,9078 | 0,7598 | 0,7262 | 0,6496 | 0,6857 |
| Validación | **0,7996** | 0,5755 | 0,6073 | 0,5421 | 0,5728 |
| Test | **0,7414** | 0,4805 | 0,5094 | 0,3803 | 0,4355 |

Hash del dataset: `d3a2af4a4310f5f5e9a982613900216420e30d6d2dec68d5942bf5d3f6c41d1c`.
Son métricas de datos sintéticos; no implican rendimiento en producción.

## Inicio rápido local

Requisitos: **Python 3.11** y `make`. MLflow corre embebido con backend sqlite; no hace
falta servidor para entrenar ni para usar la API.

```bash
cd projects/04-orion-mlops
make setup        # .venv + requirements exactos
make train        # dataset, training, MLflow local, registry alias y models/model
make test         # 50 tests (incluye integración MLflow sqlite)
make api          # http://127.0.0.1:8100
make smoke        # en otra terminal: /ready, /model y /predict
```

`make train` escribe:

- `data/churn.csv` (snapshot reproducible);
- `mlflow.db` y `mlartifacts/` (tracking local, sin servidor);
- `models/model/` con `MLmodel` y `metadata.json`;
- una versión en el registry `orion-churn` y el alias `champion`.

Comandos útiles:

```bash
make data                 # solo dataset
make coverage             # cobertura con umbral 80 %
make lint                 # ruff check + format check
make train                # reentrena; crea una nueva versión y mueve champion
make verify               # lint + cobertura
make down                 # detiene Compose (si estaba levantado)
make clean                # borra artefactos locales regenerables
```

`Settings` carga automáticamente `<proyecto>/.env` (sin sobreescribir variables ya
exportadas); Compose también lee ese archivo. Variables principales (ver
`.env.example`): `MLFLOW_TRACKING_URI`,
`MLFLOW_ARTIFACT_ROOT`, `MODEL_URI`, `FALLBACK_MODEL_URI`, `ORION_API_TOKEN`,
`API_HOST`, `API_PORT`, `MAX_BATCH_SIZE`, `MODEL_REGISTRY_NAME`,
`MODEL_REGISTRY_ALIAS`.

## MLflow: tracking y registry

### Local (default)

- `MLFLOW_TRACKING_URI=sqlite:///<proyecto>/mlflow.db`
- Artifacts en `mlartifacts/` (file URI), por experimento.
- No requiere servidor ni cuenta cloud.
- El registry vive en el mismo sqlite y se usa con `models:/orion-churn@champion`.

Por run se registran params, métricas por split, tags (`dataset_sha256`, `git_sha`,
versión de librerías), artifacts (`evaluation.json`, `metrics.json`,
`data_profile.json`, `MODEL_CARD.md`, `feature_importance.csv`) y el modelo con
firma + input example. La versión registrada recibe tags (`orion.threshold`,
`orion.test_roc_auc`, `orion.features`, `orion.library_versions`, etc.) y el alias
`champion`.

### Servidor MLflow (Compose)

`docker/mlflow.Dockerfile` instala MLflow 3.18.1, usa sqlite en `/mlflow/mlflow.db`,
sirve artifacts desde `/mlflow/artifacts` y expone **5500**. El volumen
`mlflow-data` persiste DB + artifacts. El trainer del stack registra el modelo vía
HTTP; la API carga `models:/orion-churn@champion`.

```bash
make up      # mlflow (5500) -> trainer registra -> API (8100) con alias champion
make ps
make logs
make down
```

La UI de MLflow queda en <http://localhost:5500>. Puertos no estándar: **5500**
(MLflow) y **8100** (API). `make up` usa `docker compose --wait`, por lo que requiere
Compose v2. `docker compose up -d` solo (sin trainer) deja la API degradada hasta que
exista el modelo.

Para cargar desde el registry con un servidor ya poblado:

```bash
MLFLOW_TRACKING_URI=http://localhost:5500 \
MODEL_URI=models:/orion-churn@champion \
make api
```

## API

Endpoints:

| Método | Ruta | Auth | Descripción |
|---|---|---|---|
| GET | `/health` | no | Liveness. 200 incluso degradada; incluye si el modelo está cargado |
| GET | `/ready` | no | Readiness. 503 si el modelo no está cargado |
| GET | `/model` | sí* | Nombre, versión, run, umbral, métricas, features, framework |
| POST | `/predict` | sí* | Un registro; validación Pydantic estricta |
| POST | `/predict/batch` | sí* | Hasta `MAX_BATCH_SIZE` (default 100; schema tope 500) |
| GET | `/docs` | no | OpenAPI interactivo |

\* Solo si `ORION_API_TOKEN` está definido; entonces se exige
`Authorization: Bearer <token>`. `/health` y `/ready` quedan abiertos para probes.

Ejemplo:

```bash
curl -s http://127.0.0.1:8100/health
curl -s -X POST http://127.0.0.1:8100/predict \
  -H 'Content-Type: application/json' \
  --data @scripts/predict_example.json
```

Respuesta de la evidencia local:

```json
{
  "customer_id": "CUST-000042",
  "churn_probability": 0.896102,
  "churn_prediction": true,
  "risk_band": "high",
  "threshold": 0.6474,
  "model_version": "1"
}
```

`risk_band` es `high` si `p >= umbral`, `medium` si `p >= umbral/2`, y `low` en el
resto. Los campos numéricos opcionales (`credit_score`, `utilization_ratio`,
`app_logins_30d`, `region`) aceptan `null` y se imputan. `extra="forbid"` rechaza
campos desconocidos; los rangos y categorías se validan antes de inferir.

La API no habilita CORS, limita el batch, devuelve errores sin trazas internas y
registra tiempos en `X-Process-Time-Ms`. El token es autenticación estática simple,
pensada para demo; no reemplaza OAuth2/mTLS.

## Docker

- `Dockerfile`: multi-stage `python:3.11-slim`; venv en builder, runtime sin
  compiladores, usuario no-root UID 10001, `PYTHONDONTWRITEBYTECODE`, healthcheck
  `/ready`, comando `python -m orion.api`.
- `docker/mlflow.Dockerfile`: MLflow server no-root, sqlite + artifacts en volumen,
  healthcheck `/health`.
- `docker-compose.yml`: API en **8100**, MLflow en **5500**, volúmenes
  `mlflow-data` y `model-store`; API con root filesystem read-only, `/tmp` tmpfs,
  `no-new-privileges`; trainer con profile `train`.
- La API del stack se sirve desde el registry; el volumen `model-store` mantiene una
  copia local del trainer y el Compose la usa como fallback si el registry falla.

Build manual:

```bash
make compose-config
make docker-build       # orion-api:local
make docker-test        # tests en python:3.11-slim
make docker-train       # training en python:3.11-slim
```

## Kubernetes

Manifests kustomize en `k8s/` (namespace `orion-mlops`, 6 recursos):

- Deployment de 2 réplicas, rolling update `maxUnavailable: 0`, probes
  startup/readiness/liveness, requests/limits, `runAsNonRoot`, root FS read-only,
  capabilities drop ALL, seccomp RuntimeDefault, topology spread.
- Service ClusterIP (80 → 8100).
- ConfigMap con `MODEL_URI=models:/orion-churn@champion` y
  `MLFLOW_TRACKING_URI` (ajustar al servidor real).
- Secret **por referencia**: el Deployment exige `orion-api-secrets` con
  `ORION_API_TOKEN`; usuario/clave de MLflow son opcionales. El archivo
  `secret.example.yaml` es solo plantilla y no se aplica desde kustomize.
- HPA 2→10 por CPU 70 % / memoria 80 % (requiere metrics-server).
- PDB `minAvailable: 1`.

```bash
kubectl create namespace orion-mlops
kubectl -n orion-mlops create secret generic orion-api-secrets \
  --from-literal=ORION_API_TOKEN="$(openssl rand -hex 32)"
# Editar k8s/base/kustomization.yaml: imagen/tag y luego:
kubectl kustomize k8s >/tmp/orion.yaml   # render, no aplica
kubectl diff -k k8s
kubectl apply -k k8s
kubectl -n orion-mlops rollout status deployment/orion-api
```

El cluster debe poder resolver el MLflow configurado en el ConfigMap. Estos
manifests **no despliegan MLflow** ni aprovisionan almacenamiento del registry; se
asume un servidor MLflow operativo con el modelo ya registrado. No se ejecutó nada
de esto en el entorno de entrega (sin cluster).

## CI/CD

El workflow vive en `ci/github-actions.yml` porque el monorepo reserva
`.github/workflows/` para workflows raíz. Al integrar:

```bash
cp projects/04-orion-mlops/ci/github-actions.yml .github/workflows/orion.yml
```

Jobs:

1. **lint**: instala requirements y corre `ruff check` + `ruff format --check`.
2. **test**: `pytest --cov=orion --cov-fail-under=80`, publica `coverage.xml`.
3. **image**: build con BuildKit y caché GHA; valida `docker compose config`; smoke
   del contenedor sin modelo comprobando `/health` degradado (200) y `/ready` (503).

No se hizo push de la imagen ni se ejecutó en GitHub Actions desde este entorno. El
workflow fue validado con `actionlint` (ver abajo).

## Reproducibilidad

- Versiones exactas en `requirements.txt` / `requirements-dev.txt` (Python 3.11;
  scikit-learn 1.9.1 porque 1.10 exige ≥3.12).
- Dataset determinista por `seed` + `n_samples`; hash SHA-256 en el run y en
  `metadata.json`.
- Split estratificado con `random_state=seed`; el test no participa del umbral.
- Modelo con `random_state=seed`; pipelines y umbral serializados en el artifact.
- Se registran versiones de Python, MLflow, scikit-learn, pandas y numpy.
- `git_sha` se registra si hay commit; en este repo sin commit inicial aparece
  `"unknown"` (honesto, no inventado).
- La reproducibilidad bit-a-bit entre versiones de librerías/CPU no se garantiza;
  sí la del dataset, split, seed y umbral con el entorno fijado.

## Rollout y rollback

1. Entrenar y revisar métricas/artifacts: `make train` o `make up` (trainer).
2. Confirmar la versión y el alias en MLflow (`champion`).
3. Construir y publicar la imagen con un tag inmutable (SHA) y actualizar
   `k8s/base/kustomization.yaml` (o overlay propio).
4. `kubectl diff -k k8s`, `kubectl apply -k k8s`, `kubectl rollout status`.
5. Verificar `/ready` y una predicción conocida con `/predict`.
6. Rollback de aplicación: `kubectl rollout undo deployment/orion-api`.
7. Rollback de modelo: mover el alias `champion` a la versión anterior y reiniciar
   los pods (la API carga el modelo al arrancar):
   ```python
   from mlflow.tracking import MlflowClient
   MlflowClient("http://mlflow:5500").set_registered_model_alias(
       "orion-churn", "champion", "2"
   )
   ```
   Luego `kubectl rollout restart deployment/orion-api`.
8. Para canary: publicar una segunda Deployment con `MODEL_URI` apuntando a una
   versión fija y enviar un porcentaje de tráfico; esta entrega no lo implementa.

## Límites y riesgos

- Datos sintéticos; no usar como evidencia de rendimiento real. Sin análisis de
  equidad ni validación temporal.
- Sin monitoreo de drift, performance en producción ni reentrenamiento programado.
- MLflow sqlite es single-node y no HA; sin backups cifrados ni auth/TLS en el
  Compose local. Publicarlo detrás de proxy/TLS y autenticación para uso real.
- API con token estático opcional, sin rate limiting ni cuotas por cliente; solo
  límite de batch. Sin auditoría de predicciones.
- El artifact se deserializa con skops habilitando explícitamente tipos internos
  (`numpy.dtype`, `TreePredictor`/`Tree`) porque el modelo lo genera este pipeline.
  El registry debe estar protegido contra escritura: un artefacto manipulado podría
  ser peligroso al cargarse. No se aceptan modelos de fuentes no confiables.
- La API carga el modelo al inicio; un cambio de alias requiere rollout/restart.
- scikit-learn en proceso, sin GPU ni inference server; throughput modesto.
- CI no firma la imagen (cosign), no escanea vulnerabilidades y no hace push; son
  extensiones naturales.
- Manifests K8s no aplicados; HPA depende de metrics-server y de requests válidos.
- Imagen Docker y stack Compose no construidos/ejecutados aquí por falta de espacio
  en disco del daemon (ver abajo). La ruta HTTP registry + API sí se validó con un
  MLflow server local.

## Verificación en este entorno

Fecha de ejecución: 2026-12-12. Python 3.11.18. Contenedores/procesos de prueba
detenidos al finalizar.

### Tests y cobertura (host)

```bash
make test
# 50 passed, 1 warning in 7.61s

make coverage
# 50 passed; cobertura total 87.28 % (928 statements, 118 miss)
# umbral CI: --cov-fail-under=80
```

### Tests dentro de Docker `python:3.11-slim`

El daemon no permitió construir imágenes (disco lleno), así que se ejecutó el test
suite dentro de la imagen oficial `python:3.11-slim` con el venv montado en solo
lectura, root FS read-only, `--network none` y `/tmp` tmpfs. En un entorno normal,
`make docker-test` instala las dependencias dentro del contenedor y no necesita este
venv del host.

```bash
docker run --rm --network none --read-only --tmpfs /tmp:rw,size=1g \
  --user "$(id -u):$(id -g)" \
  -v /tmp/opencode:/tmp/opencode:ro \
  -v "$PWD":/work:ro -w /work \
  -e HOME=/tmp -e PYTHONPATH=src -e PYTHONDONTWRITEBYTECODE=1 \
  python:3.11-slim \
  /tmp/opencode/orion-venv/bin/python -m pytest -q -p no:cacheprovider
# 50 passed, 1 warning in 6.88s
```

### Entrenamiento dentro de Docker `python:3.11-slim`

Mismo esquema (proyecto read-only, evidencia en `/tmp`, sqlite y artifacts en `/tmp`):

```bash
docker run --rm --network none --read-only --tmpfs /tmp:rw,size=1g \
  --user "$(id -u):$(id -g)" \
  -v /tmp/opencode:/tmp/opencode:ro \
  -v /tmp/opencode/orion-docker-evidence:/evidence:rw \
  -v "$PWD":/work:ro -w /work \
  -e HOME=/tmp -e PYTHONPATH=src -e PYTHONDONTWRITEBYTECODE=1 \
  python:3.11-slim \
  /tmp/opencode/orion-venv/bin/python -m orion.train \
  --rows 6000 --seed 42 --register --no-write-data \
  --tracking-uri sqlite:////evidence/mlflow.db \
  --artifact-root file:///evidence/mlartifacts \
  --output-dir /evidence/models/model
# run_id 4e636e8ed6834c8ca779f9ea5bbb92df · versión 1 · test ROC AUC 0.741408
# test F1 0.435484 · umbral 0.6474 · hash d3a2af...
```

El warning de MLflow sobre `getpwuid()` es esperable al usar un UID sin entrada en
`/etc/passwd` dentro de la imagen base; no afecta el artefacto.

### Registry HTTP + API

Sin usar Docker se levantó un MLflow server real (sqlite + `--serve-artifacts` en
5500), se entrenó contra HTTP, se registró `orion-churn@champion` y se arrancó la API
en 8101 con `MODEL_URI=models:/orion-churn@champion`:

```text
GET /ready  -> {"status":"ok","model_loaded":true,"model_version":"1",
                "model_source":"models:/orion-churn@champion"}
POST /predict -> churn_probability 0.896102, risk_band "high"
```

Esto valida el mismo camino que usa Compose (`http://mlflow:5500` + registry), aunque
el stack Compose completo no se pudo construir aquí.

### Validaciones estáticas

```bash
docker compose config --quiet        # exit 0
kubectl kustomize k8s               # 6 recursos renderizados
kubeconform -strict -summary ...    # Valid: 6, Invalid: 0, Errors: 0
actionlint ci/github-actions.yml    # exit 0
hadolint Dockerfile docker/mlflow.Dockerfile  # exit 0
ruff check src tests                # All checks passed
ruff format --check src tests       # OK
```

### Lo que no se ejecutó (y por qué)

- **Build de imágenes / `make up`**: el daemon Docker vive en `/` (49 GB, 100 % usado
  por otros proyectos del entorno). El build de MLflow falló con:
  ```text
  ERROR: Could not install packages due to an OSError:
  [Errno 28] No space left on device
  ```
  No se borraron imágenes ni contenedores de otros proyectos. El compose está
  validado con `docker compose config` y la ruta MLflow+registry se probó fuera de
  Docker.
- **Kubernetes**: instrucción explícita de no ejecutarlo; solo se renderizó y validó
  el schema. No hay cluster en este entorno.
- **GitHub Actions**: no se disparó. El YAML pasó `actionlint`; los comandos
  equivalentes se ejecutaron localmente.
- **Cloud/AWS/GCP**: no se usan ni se requieren credenciales.

## Licencia

MIT (ver repositorio raíz).
