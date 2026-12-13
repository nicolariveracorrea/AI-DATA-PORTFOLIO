# VECTOR — Asistente RAG empresarial

Asistente de preguntas y respuestas sobre políticas internas ficticias de **Nexo Andino
S.A.** Usa **LangChain** para el chunking, **PostgreSQL + pgvector** para la búsqueda
vectorial, embeddings locales de **384 dimensiones** y respuestas **extractivas con citas**.
No requiere OpenAI ni ningún LLM de pago para funcionar.

> **Alcance honesto:** el corpus es sintético (8 documentos), el conjunto de evaluación es
> pequeño (12 preguntas) y no es un benchmark estadístico. La generación por defecto es
> extractiva, no un LLM generativo. Los adaptadores Ollama/OpenAI están implementados y
> testeados con dobles, pero **no se ejecutaron contra proveedores reales** durante este
> trabajo.

## Estado de verificación

| Comprobación | Resultado |
|---|---|
| Tests unitarios/API/evaluación (Python 3.14, hash) | **65 passed, 1 skipped** (integración sin DB) |
| Tests en Python 3.11.18 (target del Dockerfile) | **65 passed, 1 skipped** |
| Integración real con PostgreSQL 16 + pgvector | **5 passed** |
| Cobertura unitaria | **83 %** (`app/evaluate.py` excluido) |
| Lint | `ruff check app tests` → **All checks passed** |
| Evaluación embeddings hash (`MIN_SIMILARITY=0.12`) | hit@1 **90 %** · hit@3 **100 %** · MRR **0.950** · respuesta **100 %** · abstención **100 %** |
| Evaluación sentence-transformers (`MIN_SIMILARITY=0.20`) | hit@1 **100 %** · hit@3 **100 %** · MRR **1.000** · respuesta **100 %** · abstención **100 %** |
| Modelo local real | `paraphrase-multilingual-MiniLM-L12-v2` descargado y ejecutado en CPU |
| API real contra pgvector | ingesta de 72 chunks (11,98 s con carga inicial del modelo) y consulta en ~70 ms |
| Imagen Docker de la API | **no construida** por falta de espacio en el filesystem raíz (ver límites) |

Las cifras de evaluación son de un corpus diminuto y reproducible; sirven para detectar
regresiones, no para afirmar calidad de producción.

## Arquitectura

```text
data/docs/*.{md,txt}
        │
        ▼
┌──────────────────────┐     ┌─────────────────────────────┐
│ Ingesta API/CLI      │────▶│ LangChain text splitter     │
│ docs sandbox + hash  │     │ 700 chars / 100 solape      │
└──────────────────────┘     │ secciones + metadatos       │
                             └──────────────┬──────────────┘
                                            ▼
                             ┌─────────────────────────────┐
                             │ Embedder local              │
                             │ MiniLM multilingüe · 384d   │
                             │ (hash determinista offline) │
                             └──────────────┬──────────────┘
                                            ▼
                       ┌──────────────────────────────────────┐
                       │ PostgreSQL 16 + pgvector             │
                       │ rag_documents / rag_chunks           │
                       │ vector(384) · índice HNSW coseno     │
                       └──────────────────┬───────────────────┘
                                          ▼
 Pregunta ──▶ FastAPI /query ──▶ embedding ──▶ top-k coseno + umbral
                                          │
                          ┌───────────────┴────────────────┐
                          ▼                                ▼
                 contexto suficiente               sin contexto suficiente
                          │                                │
                          ▼                                ▼
             respuesta extractiva con [n]        "No encuentro información…"
             o LLM opcional con citas            sin citas inventadas
```

**Por qué se usa LangChain de forma acotada:** `RecursiveCharacterTextSplitter` y
`langchain_core.Document` resuelven el chunking y sus metadatos. La orquestación RAG
(recuperación, umbral, abstención y citas) está escrita de forma explícita para poder
testearla y auditar cada decisión. No hay cadenas opacas ni agentes autónomos.

## Estructura

```text
08-vector-enterprise-rag/
├── app/
│   ├── api.py            # FastAPI: /health, /ingest, /query, /documents, UI
│   ├── answering.py      # respuesta extractiva, abstención y adaptadores LLM opcionales
│   ├── chunking.py       # carga y chunking LangChain con secciones y checksums
│   ├── config.py         # Settings por entorno, validaciones y secretos fuera de repr
│   ├── embeddings.py     # sentence-transformers local + HashEmbedder determinista
│   ├── evaluate.py       # evaluación hit@k, MRR, respuesta y abstención
│   ├── ingest.py         # pipeline incremental, sandbox de rutas, prune y CLI
│   ├── ratelimit.py      # ventana deslizante en memoria
│   ├── retriever.py      # top-k, umbral, citas y reescritura de referencias
│   ├── schemas.py        # contratos Pydantic estrictos
│   └── store.py          # PgVectorStore real + InMemoryVectorStore para tests/demo
├── data/docs/            # 8 políticas ficticias en español
├── docs/evidence/        # salidas crudas de la verificación
├── eval/questions.json   # 10 preguntas respondibles + 2 sin respuesta
├── sql/001_schema.sql    # tablas, vector(384), índice HNSW
├── tests/                # 65 tests + integración pgvector opcional
├── web/                  # UI HTML/CSS/JS sin dependencias externas
├── Dockerfile            # Python 3.11, usuario no root, torch CPU
├── docker-compose.yml    # pgvector/pgvector:pg16 + API, puertos 5433/8088
├── Makefile
├── requirements*.txt
└── README.md
```

## Inicio rápido con Docker

Requisitos: Docker con Compose y ~2 GB libres para la imagen (incluye PyTorch CPU).

```bash
cp .env.example .env          # cambia POSTGRES_PASSWORD
make up                       # construye API y arranca db + api
make ingest                   # indexa data/docs (idempotente)
# UI:      http://127.0.0.1:8088
# OpenAPI: http://127.0.0.1:8088/docs
# Postgres:127.0.0.1:5433
make down                     # detiene y elimina los contenedores
```

La primera ingesta descarga el modelo de embeddings desde Hugging Face (~470 MB) y lo
cachea en el volumen `hf_cache`. Si no hay internet, usa el backend léxico:

```bash
# .env
EMBEDDING_BACKEND=hash
MIN_SIMILARITY=0.12
```

y repite `make up` + `make ingest`. El backend hash no entiende sinónimos: es para tests,
CI y demo offline.

Los puertos están publicados solo en `127.0.0.1` y usan valores no estándar (`8088` API,
`5433` PostgreSQL). Cambia `API_PORT`/`POSTGRES_PORT` en `.env` si hay conflicto.

## Inicio rápido local

```bash
make install                 # crea .venv e instala requirements-dev (sin torch)
make test
make eval                    # evaluación hash offline
make demo                    # memoria + hash + autoingesta en 127.0.0.1:8088
```

`make demo` no necesita PostgreSQL ni descargas. Para el backend semántico local, usa
Python 3.11 y el archivo de embeddings:

```bash
make clean
make PYTHON=python3.11 install
.venv/bin/pip install -r requirements-embeddings.txt
.venv/bin/python -m app.evaluate --embedding-backend sentence-transformers
```

Para ejecutar la API local contra el PostgreSQL de Compose:

```bash
docker compose up -d db
export DATABASE_URL='postgresql://vector:<password>@localhost:5433/vector'
export EMBEDDING_BACKEND=sentence-transformers   # o hash + MIN_SIMILARITY=0.12
make ingest-local
make api
```

`make ingest-local` aplica el esquema antes de indexar. `make ingest` (dentro de Compose)
hace lo mismo vía CLI.

## Uso de la API

Endpoints protegidos opcionalmente con `X-API-Key` si `API_KEY` no está vacío.

| Método | Ruta | Descripción |
|---|---|---|
| `GET` | `/health` | estado, backend, documentos y chunks |
| `GET` | `/documents` | documentos indexados, checksum y número de chunks |
| `POST` | `/ingest` | indexa `{subdir, force, prune}` dentro de `DOCS_DIR` |
| `POST` | `/query` | pregunta `{question, top_k}` y devuelve respuesta + citas |
| `GET` | `/` | UI HTML |
| `GET` | `/docs` | Swagger (deshabilitado si `APP_ENV=production`) |

### Ingesta

```bash
curl -X POST http://127.0.0.1:8088/ingest \
  -H 'Content-Type: application/json' \
  -d '{"force": false, "prune": false}'
```

Salida real contra pgvector (hash, luego de una carga inicial):

```json
{
  "documents_seen": 8,
  "documents_indexed": 8,
  "documents_skipped": 0,
  "documents_empty": 0,
  "documents_pruned": 0,
  "chunks_indexed": 72,
  "embedding_backend": "sentence-transformers",
  "duration_ms": 11975.78
}
```

El mismo documento con el mismo checksum se omite en la siguiente ejecución. Tras cambiar
modelo, dimensión o parámetros de chunking es obligatorio `force`:

```bash
make ingest-force
# o: docker compose exec -T api python -m app.ingest --docs-dir /app/data/docs --force
```

### Consulta

```bash
curl -X POST http://127.0.0.1:8088/query \
  -H 'Content-Type: application/json' \
  -d '{"question":"¿Cuántos días hábiles de vacaciones corresponden después de tres años?","top_k":4}'
```

Respuesta real con sentence-transformers:

```json
{
  "answer": "Según la documentación interna: A partir del tercer año y hasta el quinto: 20 días hábiles por año. [1]",
  "citations": [
    {
      "document": "Política de vacaciones y permisos",
      "doc_id": "01-vacaciones-y-permisos",
      "chunk_id": "01-vacaciones-y-permisos:001",
      "chunk_index": 1,
      "section": "Política de vacaciones y permisos > Vacaciones anuales",
      "source_path": "01-vacaciones-y-permisos.md",
      "score": 0.7883,
      "excerpt": "A partir del tercer año y hasta el quinto: 20 días hábiles por año."
    }
  ],
  "grounded": true,
  "enough_context": true,
  "refusal_reason": null,
  "embedding_backend": "sentence-transformers",
  "answer_backend": "extractive",
  "top_k": 4,
  "latency_ms": 70.21
}
```

Pregunta fuera del corpus (real):

```json
{
  "answer": "No encuentro información suficiente en los documentos internos para responder a esa pregunta.",
  "citations": [],
  "grounded": false,
  "enough_context": false,
  "refusal_reason": "sin_evidencia_textual",
  "top_k": 4
}
```

Los chunks y citas incluyen documento, `doc_id`, `chunk_id`, índice, sección, ruta, score y
la **oración exacta** usada como evidencia. `grounded=false` siempre devuelve cero citas.

### API key y límites

```bash
export API_KEY='una-clave-larga'
curl -H "X-API-Key: una-clave-larga" http://127.0.0.1:8088/documents
```

Límites por defecto: 60 consultas/minuto y 6 ingestas/minuto por IP (ventana deslizante en
memoria). `/health` queda abierto para el healthcheck. En producción coloca la API detrás
de un gateway con TLS, autenticación de usuarios y un limitador compartido.

## Configuración principal

| Variable | Default | Notas |
|---|---|---|
| `DATABASE_URL` | `postgresql://vector:vector@localhost:5433/vector` | Compose la construye apuntando a `db` |
| `STORE_BACKEND` | `pgvector` | `memory` solo demo/tests, volátil |
| `DOCS_DIR` | `./data/docs` | raíz del sandbox de ingesta |
| `EMBEDDING_BACKEND` | `sentence-transformers` | `hash` para offline/tests |
| `EMBEDDING_MODEL` | `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` | 384 dimensiones |
| `CHUNK_SIZE` / `CHUNK_OVERLAP` | `700` / `100` | caracteres, no tokens |
| `DEFAULT_TOP_K` / `MAX_TOP_K` | `4` / `10` | el request nunca supera `MAX_TOP_K` |
| `MIN_SIMILARITY` | `0.20` | calibrar: `0.12` con hash, `0.20` con ST |
| `ANSWER_BACKEND` | `extractive` | `ollama` u `openai` opcional |
| `ANSWER_MODEL` | `qwen2.5:3b` | solo Ollama |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Compose usa `host.docker.internal` |
| `API_KEY` | vacío | vacío = sin auth (solo local) |
| `RATE_LIMIT_PER_MINUTE` | `60` | 0 desactiva |
| `INGEST_RATE_LIMIT_PER_MINUTE` | `6` | 0 desactiva |
| `AUTO_INGEST` | `false` | útil para demo; no recomendado en producción |
| `APP_ENV` | `development` | `production` desactiva Swagger |

`EMBEDDING_DIMENSION` no es configurable: el esquema SQL fija `vector(384)`. Cambiar a 768
u otra dimensión requiere una migración explícita de tabla, índice y reindexación.

## Decisiones de embeddings

**Backend por defecto: `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`.**

- **384 dimensiones**, compatible con `vector(384)` y HNSW; el índice cabe en memoria para
  corpus pequeños/medianos.
- **Multilingüe**: el corpus y las preguntas están en español; un modelo solo inglés
  perdería recall.
- **Local y gratis**: corre en CPU, no envía documentos a terceros ni requiere API key.
- **Reproducible**: versión de `sentence-transformers` y `torch` fijadas; en Docker se
  instala PyTorch CPU desde el índice oficial para evitar CUDA.
- **Costo**: la primera descarga es ~470 MB; la ingesta con 72 chunks tardó ~12 s en CPU
  (incluyendo carga del modelo) y las consultas ~70 ms.

**`HashEmbedder`** (tests, CI, demo offline y emergencia):

- Determinista entre procesos (blake2b), 384 dimensiones, sin descargas.
- Normaliza acentos, elimina stopwords, reduce plurales y canonicaliza números/ordinales
  (`tres`/`tercer` → `num3`), agrega prefijos morfológicos y bigramas.
- Es **léxico**, no semántico: no reconoce sinónimos que no compartan raíz. Se usa con
  `MIN_SIMILARITY=0.12`; no debe presentarse como equivalente al modelo denso.

**Por qué no OpenAI embeddings:** el requisito era no depender de un proveedor ni de una
API de pago. `text-embedding-3-small` (1536d) habría exigido otra tabla/índice y costo por
token; no se usó. El adaptador de respuesta para OpenAI es independiente y opcional.

Cambiar de modelo exige `make ingest-force` para que todos los chunks queden en el mismo
espacio vectorial.

## Chunking e ingesta

- `RecursiveCharacterTextSplitter` de LangChain con separadores de párrafo, línea y frase.
- Tamaño 700 caracteres y solape 100, ajustados por sección para que el prefijo de contexto
  no rompa el límite.
- Se conservan títulos y rutas de sección (`H1 > H2`); cada chunk incluye el breadcrumb para
  que el embedding tenga contexto y la cita sea legible.
- `doc_id` estable desde el nombre del archivo; `chunk_id = doc_id:NNN`; deduplicación por
  hash de contenido.
- Checksum SHA-256 del archivo permite ingesta incremental. `prune` elimina documentos que
  ya no existen, solo en ingesta completa.
- Límite de 2 MB por archivo, UTF-8 obligatorio y `.md/.markdown/.txt` únicamente.
- La ingesta API solo acepta un `subdir` relativo dentro de `DOCS_DIR`; se rechazan rutas
  absolutas, `..`, symlinks que escapan del directorio y colisiones de `doc_id`.

## Recuperación, respuesta y anti-alucinación

1. La pregunta se valida (3–1000 caracteres, campos extra prohibidos, `top_k` 1–10).
2. Se genera el embedding y se recuperan los `top_k` chunks por similitud coseno.
3. Se descartan los que no superan `MIN_SIMILARITY`. Sin candidatos → abstención.
4. **Respuesta extractiva (default):** selecciona oraciones de los chunks que cubren una
   mayoría estricta de los términos de la pregunta, prioriza coincidencias exactas y el
   ranking vectorial, y limita la respuesta al documento primario. No inventa texto.
   Si ninguna oración cubre suficiente evidencia → abstención.
5. Cada oración incluida lleva `[n]`; `citations` se renumera y solo devuelve las fuentes
   usadas, con la oración exacta como excerpt.
6. **LLM opcional:** Ollama u OpenAI compatible. El prompt trata los documentos como datos,
   exige citas `[n]`, y el código rechaza respuestas sin citas, con citas fuera de rango o
   con el token `NO_INFO`. Aun así, un LLM puede alucinar dentro de una cita: por eso no es
   el modo por defecto y no se ejecutó contra un proveedor real.

La abstención es una decisión de producto: es preferible “no lo sé” a una respuesta
plausible sin respaldo.

## Evaluación

Conjunto `eval/questions.json`: 10 preguntas respondibles de las 8 políticas y 2 preguntas
fuera del corpus (estacionamiento de bicicletas y oficina de Lisboa). Métricas:

- **hit@1 / hit@3**: el documento esperado aparece en el ranking de recuperación.
- **MRR**: recíproco del primer rango correcto.
- **respuesta**: la respuesta está grounded y cita el documento esperado.
- **abstención**: las preguntas sin respuesta no devuelven citas.

Resultados reales (top_k=4, corpus 8 documentos / 72 chunks):

| Backend | Umbral | hit@1 | hit@3 | MRR | Respuesta | Abstención |
|---|---:|---:|---:|---:|---:|---:|
| Hash (offline) | 0.12 | 90 % | 100 % | 0.950 | 100 % | 100 % |
| MiniLM multilingüe | 0.20 | 100 % | 100 % | 1.000 | 100 % | 100 % |

```bash
make eval      # hash, sin descargas
make eval-st   # requiere requirements-embeddings.txt y modelo descargado
```

**Limitaciones de la evaluación:** 12 casos escritos a mano, preguntas y corpus sintéticos,
sin LLM juez, sin RAGAS, sin conjunto held-out. Un 100 % en 12 casos no implica 100 % en
producción. El valor está en la reproducibilidad y en que los tests detectan regresiones de
recuperación/abstención.

## Tests

```bash
make test          # unitarios, API y evaluación; sin DB ni descargas
make test-cov      # cobertura
make lint
docker compose up -d db
TEST_DATABASE_URL='postgresql://vector:<password>@localhost:5433/vector' make integration
```

Cobertura de casos:

- Chunking: tamaño, secciones, fences markdown, frontmatter, determinismo y path traversal.
- Embeddings: dimensión, normalización, determinismo, ranking léxico y morfología española.
- Store: reemplazo por documento, chunks obsoletos, borrado, dimensiones y top-k.
- Ingesta: incremental por checksum, `force`, `prune`, subdirectorios, symlinks, colisiones y
  documentos vacíos.
- Recuperación: umbral, abstención por falta de contexto, abstención por falta de evidencia
  textual aunque el vector sea alto, reordenamiento de citas y `top_k` acotado.
- LLM opcional: parseo de citas válidas/ inválidas, `NO_INFO`, ausencia de citas y falta de
  API key; sin llamadas de red reales.
- API: fake store/retriever, validación Pydantic, 401/429/502/503, ingesta, health degradado,
  headers CSP y UI estática.
- Integración: esquema `vector(384)`, índice HNSW, ingesta, búsqueda, consulta e idempotencia
  contra PostgreSQL/pgvector real.

## Seguridad

Controles implementados:

- **Auth opcional** con `X-API-Key` y comparación en tiempo constante; protege consulta,
  documentos e ingesta. `/health` es público para el orquestador.
- **Límite de tasa** por IP en `/query` e `/ingest`; la ingesta tiene lock para evitar
  ejecuciones concurrentes en una instancia.
- **Validación estricta**: Pydantic con `extra="forbid"`, longitudes, `top_k` acotado y
  `subdir` relativo.
- **Sandbox de archivos**: solo `DOCS_DIR`, extensiones permitidas, límite de 2 MB, UTF-8,
  sin `..`, sin rutas absolutas y resolución de symlinks.
- **SQL parametrizado** en todas las consultas; el cast `%s::vector` nunca interpola texto
  de usuario.
- **Sin CORS wildcard**; UI y API comparten origen. CSP, `X-Content-Type-Options`,
  `X-Frame-Options`, `Referrer-Policy` y `Permissions-Policy`; HSTS si llega HTTPS.
- **UI sin `innerHTML` con datos**: se usa `textContent`; API key opcional en
  `sessionStorage`, nunca en el HTML.
- **Contenedor no root** (UID 10001), `no-new-privileges`, puertos ligados a localhost,
  dependencias fijadas y secretos por entorno. `Settings` excluye DSN, API key y clave de
  OpenAI de su `repr`.
- **Anti-alucinación**: umbral, abstención, citas obligatorias y rechazo de respuestas LLM
  sin referencias válidas.
- **Prompt injection**: el modo extractivo no sigue instrucciones del documento; en modo
  LLM los fragmentos se delimitan y el prompt indica tratarlos como datos. Es una mitigación,
  no una garantía.

Riesgos y límites conscientes:

- `API_KEY` vacía por defecto para demo local. Cualquier despliegue compartido debe fijarla
  y añadir autenticación de usuarios/RBAC; no hay multi-tenant ni aislamiento por fila.
- El limitador es **por proceso y en memoria**; con réplicas hace falta un gateway/Redis.
- No hay auditoría de consultas, gestión de secretos, TLS propio, WAF ni límite de body a
  nivel de proxy. Se recomienda terminación TLS y límites en el reverse proxy.
- No se validan permisos del documento por usuario: quien consulta ve todo el corpus.
- El modo LLM no es determinista ni verificable factualmente; las citas reducen pero no
  eliminan el riesgo. Mantén `extractive` si la trazabilidad es requisito.
- El corpus es ficticio y no contiene PII; no se probó con datos personales reales.
- El hash embedder es léxico y no apto para semántica de producción.

## Límites técnicos y próximos pasos

- Chunking por caracteres, no por tokens del modelo; para corpus grandes conviene medir
  tokens y ajustar tamaño/overlap.
- Sin PDFs, OCR, tablas complejas ni ingesta desde S3/SharePoint. Solo texto markdown/txt.
- Sin búsqueda híbrida BM25 + vectorial, sin reranker y sin expansión de consultas. Son las
  mejoras con mayor impacto esperado en recall.
- HNSW está creado y verificado, pero no se hizo benchmark de latencia/recall a escala.
- Conexión a PostgreSQL por operación (sin pool) y API síncrona para ingesta/consulta;
  suficiente para esta demo, no para alto QPS.
- Sin migraciones versionadas (Alembic): `CREATE IF NOT EXISTS` es idempotente, pero un
  cambio de dimensión exige migración manual.
- `STORE_BACKEND=memory` y la UI son para demo; no persistir datos reales ahí.
- La imagen Docker incluye PyTorch CPU (~2 GB). Se puede separar el servicio de embeddings
  o usar un modelo más pequeño/ONNX en producción.
- El flujo de ingesta no está diseñado para múltiples escritores concurrentes entre
  réplicas; usar una cola o lock distribuido.

## Evidencias de ejecución

Comandos ejecutados en este entorno (Linux, 12 de diciembre de 2026, Python 3.14.10 y
3.11.18). El detalle crudo está en [`docs/evidence/verification.md`](docs/evidence/verification.md).

```text
$ make test
65 passed, 1 skipped

$ .venv311/bin/pytest -q              # Python 3.11.18, target del Dockerfile
65 passed, 1 skipped

$ make lint
All checks passed!

$ pytest --cov=app
TOTAL 83 %

$ TEST_DATABASE_URL=postgresql://...@localhost:5433/vector .venv/bin/pytest -m integration -q
5 passed

$ MIN_SIMILARITY=0.12 .venv/bin/python -m app.evaluate --embedding-backend hash
hit@1=90.00% hit@3=100.00% MRR=0.950 respuestas=100.00% abstención=100.00% global=100.00%

$ .venv311/bin/python -m app.evaluate --embedding-backend sentence-transformers
hit@1=100.00% hit@3=100.00% MRR=1.000 respuestas=100.00% abstención=100.00% global=100.00%

$ docker compose config --quiet
OK (config válida)

$ docker inspect --format '{{.State.Health.Status}}' vector-enterprise-rag-db-1
healthy

$ curl http://127.0.0.1:8088/health
{"status":"ok","database":true,"documents":8,"chunks":72,
 "embedding_backend":"sentence-transformers", ...}
```

El contenedor `pgvector/pgvector:pg16` se ejecutó realmente y validó el esquema `vector(384)`,
el índice HNSW coseno, la ingesta y la búsqueda. La API se ejecutó en el venv Python 3.11
contra ese contenedor (no dentro de una imagen de la API). Los tests de integración crean y
truncan sus propias tablas, y el contenedor se detuvo al terminar.

**Sobre Docker:** el daemon exige `newgrp docker -c '…'` en esta máquina. El filesystem raíz
estaba al 100 % (`/dev/nvme0n1p2 49G/49G, 0 disponible`), por lo que no se construyó la
imagen de la API para no llenar/romper el daemon ni tocar imágenes de otros proyectos. Para
la verificación se ejecutó PostgreSQL en contenedor con el volumen de datos en el disco
grande (`/home`) y la API en un venv **Python 3.11.18** con exactamente los pins de
`requirements*.txt`. Comando pendiente de ejecutar en un entorno con espacio:

```bash
docker compose build api
```

## Datos y licencia

Todas las políticas de `data/docs` son ficticias, creadas para el portafolio. No hay PII
real. Código disponible bajo licencia MIT (ver repositorio raíz).

**No se usó ningún LLM de pago ni se enviaron documentos a APIs externas.** El único modelo
externo es sentence-transformers, descargado desde Hugging Face y ejecutado localmente en
CPU.
