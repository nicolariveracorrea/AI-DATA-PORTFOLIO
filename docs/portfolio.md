# Portafolio: criterios de diseño y evidencia

## Tesis

Este portafolio no busca acumular logos de tecnologías. Busca demostrar **criterio de ingeniería** en cuatro dimensiones:

1. **Datos correctos:** contratos, granularidad, deduplicación, calidad y reconciliación.
2. **Sistemas operables:** idempotencia, reintentos, observabilidad, seguridad y costo.
3. **IA útil:** métricas adecuadas, evaluación, límites y serving reproducible.
4. **Comunicación:** cada decisión tiene un README, un diagrama y una forma de verificarla.

## Matriz de evidencia

| Proyecto | Evidencia local reproducible | Evidencia que requiere entorno externo |
|---|---|---|
| AURORA | jobs Spark locales, Parquet, SQL, tests | AWS S3/Glue; Terraform validado, no aplicado |
| SENTINEL | modelo XGBoost, API, tests, Kafka local | Kafka productivo, monitoreo de drift |
| ATLAS | Terraform fmt/validate, tests de transformación | AWS apply, Glue/Redshift reales |
| ORION | MLflow local, entrenamiento, API, tests | Registry/MLflow productivo, clúster K8s |
| TITAN | tests Java, API, Compose con Redis/RabbitMQ/Postgres | operación distribuida real |
| HELIOS | entrenamiento TensorFlow, métricas, API | Power BI Service, datos productivos |
| VECTOR | ingestión, pgvector, recuperación, citas, tests | LLM de pago, corpus real |
| ODYSSEY | dbt build/test local con DuckDB | BigQuery, Power BI Service |
| CHRONOS | Prometheus/Grafana/alertas, tests | infraestructura de producción |

## Regla de honestidad

En una entrevista:

- **Sí:** "Este pipeline lo ejecuté localmente; aquí están los tests, logs y salidas."
- **Sí:** "Este Terraform lo validé, pero no hice apply porque no tengo cuenta/credenciales."
- **Sí:** "Este dashboard de Power BI está especificado con medidas DAX y exports; no generé el `.pbix`."
- **No:** "Ejecuté DataStage/ODI/AWS/BigQuery" si no hay evidencia.

La habilidad senior no es ocultar lo que falta: es saber **qué falta, por qué y cómo se cerraría**.

## Orden recomendado para revisar

1. **AURORA** — fundamentos de lakehouse y calidad.
2. **ODYSSEY** — modelado analítico y tests dbt.
3. **SENTINEL** — ML aplicado a negocio y serving.
4. **HELIOS** — series temporales y evaluación.
5. **ORION** — ciclo de vida del modelo.
6. **VECTOR** — recuperación y evaluación de RAG.
7. **TITAN** — consistencia transaccional.
8. **ATLAS** — plataforma cloud y seguridad.
9. **CHRONOS** — operación y SLOs.

## Checklist de entrevista

- Explicar el **problema de negocio** antes que la herramienta.
- Justificar la **granularidad** de cada tabla.
- Nombrar una **decisión trade-off** y su costo.
- Mostrar una **falla real** encontrada y cómo se corrigió.
- Separar **lo ejecutado** de **lo diseñado**.
- Cerrar con el **siguiente paso** que tomarías con más tiempo/datos.

## Datos

Todos los datasets son sintéticos y deterministas (semillas). No contienen PII real. Los nombres de empresas y documentos son ficticios.

## Limitaciones transversales

- Los proyectos cloud no se ejecutaron contra AWS/GCP.
- Power BI no se generó como `.pbix`; se entregan exports, medidas DAX y especificación.
- Los modelos son demostrativos, no aptos para decisiones financieras reales.
- La seguridad es de referencia local; producción requiere identidad, secret manager, TLS, auditoría y gobierno.
