# Evidencia de verificación — VECTOR

Fecha: 2026-12-12. Entorno Linux x86_64. Este archivo registra comandos ejecutados y
resultados observados; no reemplaza los tests ni el README.

## Tests y lint

```text
$ cd projects/08-vector-enterprise-rag
$ make test                          # Python 3.14.10, .venv
65 passed, 1 skipped in 0.99s

$ .venv311/bin/pytest -q             # Python 3.11.18, target del Dockerfile
65 passed, 1 skipped in 0.95s

$ .venv/bin/ruff check app tests
All checks passed!

$ .venv/bin/pytest --cov=app --cov-report=term-missing -q
TOTAL 1270 222 83%
65 passed, 1 skipped
```

El test omitido es `tests/test_integration_pgvector.py` cuando `TEST_DATABASE_URL` no está
definido.

## Integración real con PostgreSQL/pgvector

Contenedor: `pgvector/pgvector:pg16` (PostgreSQL 16.16), puerto local 5433.

```text
$ docker inspect --format '{{.State.Health.Status}}' vector-enterprise-rag-db-1
healthy

$ TEST_DATABASE_URL='postgresql://vector:***@localhost:5433/vector' \
    .venv311/bin/pytest -m integration -q
.....                                                                [100%]
5 passed, 65 deselected in 1.11s

$ docker compose config --quiet
OK (sin salida, código 0)
```

La integración verifica:

- columna `vector(384)` en `rag_chunks`;
- índice HNSW con `vector_cosine_ops`;
- `ensure_schema()` idempotente;
- ingesta de los 8 documentos y 72 chunks;
- búsqueda vectorial y consulta con cita correcta;
- segunda ingesta incremental omite los 8 documentos y una ingesta `force` los reindexa;
- API `/health` y `/query` con `PgVectorStore` real.

La base de datos usada se truncó al inicio y al final de la suite. El contenedor y la red
de Compose se eliminaron al terminar (`docker compose down`); no quedaron contenedores
`vector-enterprise-rag-*` activos.

## API y modelo local real

Se ejecutó la API con `.venv311` (Python 3.11.18), sentence-transformers 6.3.0,
torch 2.9.1+cpu y el modelo `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`
descargado desde Hugging Face y ejecutado localmente. No se usó un LLM de pago.

Salud:

```json
{"status":"ok","database":true,"documents":8,"chunks":72,
 "embedding_backend":"sentence-transformers",
 "embedding_model":"sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
 "answer_backend":"extractive"}
```

Ingesta forzada con el modelo local:

```json
{"documents_seen":8,"documents_indexed":8,"documents_skipped":0,
 "documents_empty":0,"documents_pruned":0,"chunks_indexed":72,
 "embedding_backend":"sentence-transformers","duration_ms":11975.78}
```

Consulta real:

```json
{"answer":"Según la documentación interna: A partir del tercer año y hasta el quinto: 20 días hábiles por año. [1]",
 "citations":[{"document":"Política de vacaciones y permisos",
 "doc_id":"01-vacaciones-y-permisos","chunk_id":"01-vacaciones-y-permisos:001",
 "chunk_index":1,"section":"Política de vacaciones y permisos > Vacaciones anuales",
 "score":0.7883,"excerpt":"A partir del tercer año y hasta el quinto: 20 días hábiles por año."}],
 "grounded":true,"enough_context":true,"refusal_reason":null,
 "embedding_backend":"sentence-transformers","answer_backend":"extractive",
 "top_k":4,"latency_ms":70.21}
```

Abstención para una pregunta fuera del corpus:

```json
{"answer":"No encuentro información suficiente en los documentos internos para responder a esa pregunta.",
 "citations":[],"grounded":false,"enough_context":false,
 "refusal_reason":"sin_evidencia_textual"}
```

## Evaluación

```text
$ MIN_SIMILARITY=0.12 .venv/bin/python -m app.evaluate --embedding-backend hash
hit@1=90.00% hit@3=100.00% MRR=0.950 respuestas=100.00% abstención=100.00% global=100.00%

$ HF_HOME=.data/hf .venv311/bin/python -m app.evaluate \
    --embedding-backend sentence-transformers
hit@1=100.00% hit@3=100.00% MRR=1.000 respuestas=100.00% abstención=100.00% global=100.00%
```

Conjunto: 10 preguntas respondibles + 2 fuera del corpus (`eval/questions.json`). Es un
conjunto sintético y pequeño; los porcentajes no constituyen un benchmark de producción.

## Embarcado / Docker

- `docker compose config --quiet`: válido.
- PostgreSQL/pgvector: ejecutado y validado como se describe arriba.
- Imagen Docker de la API: **no construida**. El daemon solo es accesible con
  `newgrp docker -c '…'`; además el filesystem raíz estaba lleno:

  ```text
  /dev/nvme0n1p2   49G   49G     0 100% /
  ```

  El primer intento de inicializar PostgreSQL sobre el volumen nombrado en el disco raíz
  falló con:

  ```text
  initdb: error: could not create directory "/var/lib/postgresql/data/pg_wal":
  No space left on device
  ```

  Para no borrar imágenes/volúmenes de otros proyectos, la verificación de PostgreSQL usó
  un bind mount bajo este proyecto (`.data/`) mediante un override temporal en
  `/tmp/opencode/`. La API se validó en un venv Python 3.11 con los pins exactos, no dentro
  de una imagen construida. Comando pendiente en un entorno con espacio:

  ```bash
  docker compose build api
  ```

- No quedaron contenedores ni redes de este proyecto en ejecución.

## Tests que no se ejecutaron

- Llamadas reales a Ollama u OpenAI: los adaptadores se probaron con dobles (`_complete`
  simulado) para citas válidas, ausentes, inválidas y `NO_INFO`; no se enviaron documentos
  a ningún proveedor.
- Benchmark de HNSW a escala, RAGAS/LLM-as-judge, PDFs/OCR y cargas concurrentes: fuera
  del alcance de esta implementación.
