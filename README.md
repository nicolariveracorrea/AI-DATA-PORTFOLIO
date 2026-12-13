<div align="center">

<img src="docs/assets/profile-banner.png" alt="Nicolás Rivera Correa — Data & AI Engineering" width="100%" />

# Nicolás Rivera Correa

**Data & AI Engineering · ETL · Machine Learning · Backend**

Cali, Colombia · Abierto a roles junior / trainee en datos e IA

[![Portafolio](https://img.shields.io/badge/Ver_portafolio-8b5cf6?style=for-the-badge&logo=googlechrome&logoColor=white)](https://nicolariveracorrea.github.io/AI-DATA-PORTFOLIO/)
[![CV](https://img.shields.io/badge/Descargar_CV-111827?style=for-the-badge&logo=adobeacrobatreader&logoColor=white)](docs/assets/cv.pdf)
[![LinkedIn](https://img.shields.io/badge/LinkedIn-0A66C2?style=for-the-badge&logo=linkedin&logoColor=white)](https://www.linkedin.com/in/nicolas-rivera-correa-26a06a314/)
[![Email](https://img.shields.io/badge/Email-EA4335?style=for-the-badge&logo=gmail&logoColor=white)](mailto:nicolas.rivera_cor@uao.edu.co)

</div>

---

## Perfil

Estudiante de **Ingeniería de Datos e Inteligencia Artificial** (UAO, 2024–en curso) con experiencia construyendo soluciones de datos de punta a punta: ingesta, calidad, modelado, automatización, API y visualización.

Me interesa el trabajo donde el dato tiene que ser **correcto, observable y útil**: pipelines que se pueden auditar, modelos que se pueden explicar y productos que alguien realmente puede usar. Actualmente colaboro como desarrollador web en **FUNCAPAZE** y como colaborador técnico en el **Observatorio de Salud Territorial del Perú**.

```text
Data Engineering   Python · SQL · PL/SQL · PySpark · Airflow · dbt · Kafka
Data Stores        PostgreSQL · MySQL · Oracle · DuckDB · BigQuery · Parquet
Machine Learning   scikit-learn · XGBoost · TensorFlow · MLflow · LangChain
Backend & Cloud    FastAPI · Django · Docker · Terraform · Linux · Prometheus
```

---

## Portafolio

<a href="https://nicolariveracorrea.github.io/AI-DATA-PORTFOLIO/">
  <img src="docs/assets/portfolio-preview.png" alt="Vista del portafolio de Nicolás Rivera" width="100%" />
</a>

<p align="center">
  <a href="https://nicolariveracorrea.github.io/AI-DATA-PORTFOLIO/"><strong>Explorar el sitio completo →</strong></a>
</p>

Los nueve proyectos son **independientes, reproducibles y usan datos sintéticos**. Cada README declara qué se ejecutó realmente, qué quedó implementado sin credenciales y qué está fuera del alcance local.

---

## Proyectos

### Data Engineering & Analytics

| Proyecto | Qué demuestra | Stack | Evidencia local |
| --- | --- | --- | --- |
| **[AURORA](projects/01-aurora-banking-lakehouse)** · Banking Lakehouse | Lakehouse medallion con 24.960 transacciones, deduplicación, 18 reglas de calidad y tablas gold | PySpark · Parquet · SQL · Terraform · AWS Glue | 37 tests; Terraform validado; AWS no desplegado |
| **[ATLAS](projects/03-atlas-cloud-lakehouse)** · Cloud Lakehouse | Ingesta y calidad para un lakehouse cloud, IaC y consultas analíticas | Terraform · AWS S3/Glue/Redshift · PySpark · SQL | 72 tests + 1 skip; `fmt`/`validate`; AWS no ejecutado |
| **[ODYSSEY](projects/09-odyssey-analytics)** · Analytics Engineering | Modelo dimensional, 13 modelos SQL, tests y export para BI | dbt · DuckDB · Power BI · DAX | 133 nodos PASS; 115 tests; `.pbix` no generado |

### AI & Machine Learning

| Proyecto | Qué demuestra | Stack | Evidencia local |
| --- | --- | --- | --- |
| **[SENTINEL](projects/02-sentinel-fraud-detection)** · Fraud Detection | Detección de fraude con split temporal, umbral por costo y API de scoring | Python · XGBoost · Kafka · FastAPI | ROC-AUC 0,932; 66 tests + 1 skip; Kafka real |
| **[HELIOS](projects/07-helios-energy-forecast)** · Energy Forecast | Pronóstico de demanda eléctrica por región con red GRU | TensorFlow · Python · FastAPI · Power BI | 51 tests; MAE 68,67 vs 93,34 naive |
| **[VECTOR](projects/08-vector-enterprise-rag)** · Enterprise RAG | RAG con recuperación vectorial, citas, evaluación y API | LangChain · PostgreSQL/pgvector · FastAPI | 65 tests + 1 skip; 5 integración; cobertura 83% |
| **[ORION](projects/04-orion-mlops)** · MLOps | Entrenamiento, registry, serving y monitoreo de modelos | MLflow · Docker · Kubernetes · GitHub Actions | 50 tests; cobertura 87,28%; K8s validado estático |

### Backend & Observability

| Proyecto | Qué demuestra | Stack | Evidencia local |
| --- | --- | --- | --- |
| **[TITAN](projects/06-titan-order-platform)** · Order Platform | Pedidos e inventario con idempotencia, outbox y eventos | Java 21 · Spring Boot · PostgreSQL · Redis · RabbitMQ | 43 tests; smoke Compose real |
| **[CHRONOS](projects/10-chronos-observability)** · Observability | Monitoreo de servidores, aplicaciones y ETL con alertas | Prometheus · Grafana · Alertmanager · Docker · Bash | 83 + 19 + 9 checks; stack real |

---

## Proyecto destacado · NEXUS

[![NEXUS](https://img.shields.io/badge/NEXUS-Enterprise_Data_Integration-8b5cf6?style=for-the-badge)](https://github.com/nicolariveracorrea/NEXUS)

Plataforma de integración de datos con **Oracle Database 23ai, PL/SQL, Bash, MySQL, PostgreSQL y un dashboard operativo**. Es el proyecto más cercano a un entorno empresarial: staging, reglas de calidad, SCD2, hechos, reconciliación, watermarks y auditoría por corrida.

```text
Run 5 · full · SUCCESS
CRM 2.500 · ERP 16.908 · POS 31.447
DQ 14 reglas · 0 críticas
42.492 hechos · VERIFICATION PASSED
```

> NEXUS se mantiene en un repositorio separado. DataStage y ODI están documentados como artefactos para un entorno licenciado; **no se simularon ejecuciones**.

---

## Cómo está construido este portafolio

- **Un monorepo, nueve proyectos autocontenidos**: cada uno tiene su propio README, Makefile, datos sintéticos, tests y límites explícitos.
- **Verificación estática central**: `make verify` valida sintaxis Bash/Python, JSON, enlaces relativos e inventario de READMEs.
- **Tests por proyecto**: cada README indica el comando exacto y qué dependencias necesita.
- **Sin secretos ni datos reales**: los datasets son generados; las credenciales de ejemplo son locales.
- **Alcance honesto**: AWS, GCP, BigQuery, Power BI, Kubernetes y DataStage/ODI se entregan como IaC, manifiestos o guías cuando no hay credenciales para ejecutarlos.

```bash
git clone https://github.com/nicolariveracorrea/AI-DATA-PORTFOLIO.git
cd AI-DATA-PORTFOLIO

make verify                      # validación estática del monorepo
make -C projects/02-sentinel-fraud-detection test
make -C projects/09-odyssey-analytics test
```

`make test-all` recorre todos los proyectos, pero requiere las dependencias de cada stack (Docker, Python, Java, Terraform). Los READMEs indican cómo preparar cada entorno.

---

## Estructura

```text
AI-DATA-PORTFOLIO/
├── docs/                 # sitio GitHub Pages, CV y assets
│   ├── index.html
│   ├── cv.html
│   └── assets/
├── projects/
│   ├── 01-aurora-banking-lakehouse/
│   ├── 02-sentinel-fraud-detection/
│   ├── 03-atlas-cloud-lakehouse/
│   ├── 04-orion-mlops/
│   ├── 06-titan-order-platform/
│   ├── 07-helios-energy-forecast/
│   ├── 08-vector-enterprise-rag/
│   ├── 09-odyssey-analytics/
│   └── 10-chronos-observability/
├── scripts/verify_all.sh
├── Makefile
└── README.md
```

El proyecto **05 / ARGUS** no forma parte de esta entrega.

---

## Contacto

- **Email:** [nicolas.rivera_cor@uao.edu.co](mailto:nicolas.rivera_cor@uao.edu.co)
- **LinkedIn:** [nicolas-rivera-correa-26a06a314](https://www.linkedin.com/in/nicolas-rivera-correa-26a06a314/)
- **GitHub:** [nicolariveracorrea](https://github.com/nicolariveracorrea)
- **Ubicación:** Cali, Colombia · disponibilidad remota

---

<div align="center">

<sub>Construido con foco en datos correctos, sistemas observables y resultados explicables.</sub>

</div>
