# AI & Data Portfolio — 9 proyectos ejecutables

Portafolio técnico con **9 proyectos independientes** de datos, IA, plataforma y observabilidad. Cada carpeta incluye código, datos sintéticos, tests, Docker/Makefile y documentación de arquitectura.

> **Alcance honesto:** todo lo que dice "local" se puede ejecutar sin cuentas cloud. Los proyectos AWS/GCP/Power BI incluyen Terraform, SQL, modelos dbt o artefactos de BI reales, pero **no se ejecutaron contra la nube** porque este entorno no tiene credenciales. No hay simulaciones presentadas como ejecuciones reales.

## Proyectos

| # | Proyecto | Problema | Stack principal | Ejecución local |
|---|----------|----------|-----------------|-----------------|
| 1 | **AURORA** | Lakehouse bancario: ingesta, calidad y agregados | PySpark, Parquet, SQL, AWS/Glue/Terraform | Spark local |
| 2 | **SENTINEL** | Detección de fraude en streaming | Python, XGBoost, Kafka, FastAPI | API + Kafka Docker |
| 3 | **ATLAS** | Lakehouse cloud S3 → Glue → Redshift | AWS S3, Glue, Redshift, Terraform | IaC + transformaciones locales |
| 4 | **ORION** | Entrenamiento, registro y despliegue de modelos | MLflow, Docker, Kubernetes, GitHub Actions | MLflow + API |
| 6 | **TITAN** | Pedidos e inventario distribuido | Java, Spring Boot, Redis, RabbitMQ | Docker Compose |
| 7 | **HELIOS** | Pronóstico de consumo energético | TensorFlow, Python, Power BI | Entrenamiento + API |
| 8 | **VECTOR** | Asistente RAG sobre documentos internos | LangChain, PostgreSQL, pgvector | Docker Compose |
| 9 | **ODYSSEY** | Transformación analítica y BI | BigQuery, dbt, Power BI | dbt + DuckDB local |
| 10 | **CHRONOS** | Monitoreo de servidores, apps y ETL | Prometheus, Grafana, Docker, Bash | Stack Docker |

**No incluido:** ARGUS (proyecto 5), según lo pedido.

## Proyecto bonus

**NEXUS** — plataforma de integración de datos Oracle/PLSQL/Bash con dashboard, desarrollada y ejecutada contra Oracle 23ai real:  
https://github.com/nicolariveracorrea/NEXUS

Se mantiene en un repositorio separado porque su foco es DataStage/ODI/Oracle, no este portafolio de 9 módulos.

## Estructura

```text
projects/
  01-aurora-banking-lakehouse/
  02-sentinel-fraud-detection/
  03-atlas-cloud-lakehouse/
  04-orion-mlops/
  06-titan-order-platform/
  07-helios-energy-forecast/
  08-vector-enterprise-rag/
  09-odyssey-analytics/
  10-chronos-observability/
docs/
  portfolio.md          # criterios de diseño y matriz de evidencia
scripts/
  verify_all.sh         # validación estática (bash/python/JSON/links)
```

Cada proyecto es autocontenido:

```bash
cd projects/02-sentinel-fraud-detection
cat README.md
make test        # o el comando indicado en su README
make up          # cuando aplica Docker Compose
```

## Qué demuestra cada proyecto

- **AURORA:** modelado medallion, Spark, particionado, deduplicación, calidad y SQL analítico.
- **SENTINEL:** features transaccionales, desbalance de clases, umbrales de decisión, scoring de baja latencia y streaming.
- **ATLAS:** diseño cloud seguro, IaC, catálogo, Glue/Redshift, costo y gobierno.
- **ORION:** tracking de experimentos, model registry, empaquetado, despliegue K8s y CI.
- **TITAN:** consistencia de inventario, idempotencia, mensajería, caché y pruebas de concurrencia.
- **HELIOS:** series temporales, ventanas, métricas de error, serving y modelo de datos para BI.
- **VECTOR:** chunking, embeddings, búsqueda vectorial, citas y evaluación de recuperación.
- **ODYSSEY:** capas staging/intermediate/marts, tests dbt, documentación y medidas DAX.
- **CHRONOS:** SLIs/SLOs, exporters, alertas, dashboards y runbooks.

## Verificación

```bash
make verify
```

El script valida sintaxis de scripts, Python y JSON, además de enlaces relativos y que cada proyecto tenga README. **No reemplaza los tests de cada proyecto**; esos se ejecutan por separado con `make -C projects/<nombre> test`. Los README indican qué se ejecutó realmente y qué requiere Docker, Java, cloud o Power BI.

## CI

La plantilla de GitHub Actions está en `ci/portfolio-static-checks.yml`. Para activarla, cópiala a `.github/workflows/ci.yml` con un token que tenga el scope `workflow`; el token OAuth usado para publicar este repositorio no tenía ese permiso. El comando que ejecuta es el mismo `bash scripts/verify_all.sh` de `make verify`.

## Convenciones

- Datos sintéticos, reproducibles y sin PII real.
- Secretos por variables de entorno; `.env` ignorado.
- Tests unitarios para la lógica crítica.
- README con arquitectura, decisiones, límites y evidencias.
- Los artefactos cloud no se presentan como ejecutados si no lo fueron.

## Licencia

MIT.
