# Kafka local — evidencia

Fecha: 2026-12-12. Broker **Apache Kafka 3.9.1 en modo KRaft** (sin ZooKeeper), contenedor `sentinel-kafka`, escuchando en el host en `localhost:19092`.

## Qué se ejecutó

Se levantó un broker real y se ejecutó la prueba de integración marcada como `kafka`:

```bash
docker run --rm --network host \
  -v "$PWD:/work" -w /work --user 1000:1000 \
  -e PYTHONPATH=/work/src \
  -e SENTINEL_KAFKA_INTEGRATION=1 \
  -e KAFKA_BOOTSTRAP_SERVERS=localhost:19092 \
  sentinel-fraud-test \
  python -m pytest -p no:cacheprovider -o addopts="" \
  -m kafka tests/test_kafka_integration.py -q
```

Salida real:

```text
1 passed, 221 warnings in 41.64s
```

La prueba:

1. Crea tópicos únicos para la ejecución.
2. Produce dos transacciones sintéticas.
3. Las procesa con un scorer de prueba (stub determinista).
4. Publica una alerta en el tópico de alertas (`fraud.alerts` por defecto).
5. Consume la alerta y valida su contenido.
6. Borra los tópicos creados.

## Tópicos y configuración

| Variable | Default | Uso |
|---|---|---|
| `KAFKA_BOOTSTRAP_SERVERS` | `localhost:19092` en el compose | Conexión del producer/consumer |
| `KAFKA_TRANSACTION_TOPIC` | `transactions.raw` | Entrada de transacciones |
| `KAFKA_ALERT_TOPIC` | `fraud.alerts` | Salida de alertas |
| `KAFKA_CONSUMER_GROUP` | `sentinel-consumer` | Grupo del consumidor |

El compose incluye Kafka KRaft, la API, el consumidor y un servicio `kafka-init` que crea los tópicos con permisos para el usuario de la aplicación. Los puertos están en loopback: API `18000`, Kafka `19092`.

## Qué NO se ejecutó

- El proceso `sentinel.kafka.consumer` completo en un stack API + consumer + producer estable. El disco raíz se llenó al intentar el stack completo; los contenedores se eliminaron con `docker compose down -v`.
- Garantías exactly-once, múltiples brokers, caída/recuperación de broker, DLQ y monitoreo de lag.
- Kafka gestionado en cloud (MSK/Confluent) o autenticación SASL/TLS.

Por tanto, la evidencia acredita **transporte Kafka real y una prueba de integración end-to-end del productor, scoring y alerta**, no una operación de streaming de producción.

## Reproducción

```bash
cd projects/02-sentinel-fraud-detection
docker compose up -d kafka kafka-init
# esperar healthy
make test-kafka
docker compose down -v
```

El comando exacto y las variables pueden variar si se cambia el compose; revisar `README.md` y `docker-compose.yml` antes de ejecutarlo.
