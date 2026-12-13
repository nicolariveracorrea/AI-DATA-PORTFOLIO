# TITAN — plataforma distribuida de pedidos e inventario

Implementación ejecutable de un sistema de pedidos con **Java 21 + Spring Boot 3.3**,
**PostgreSQL** como almacén durable, **Redis** como puerta atómica de stock y
**RabbitMQ** para el evento `order.created`. Incluye API REST con validación,
idempotencia y Problem Details, patrón **transactional outbox**, consumidor
idempotente, Docker Compose con healthchecks y tests JUnit que no necesitan
infraestructura.

> El objetivo no es "una demo que arranca": es enseñar dónde están las carreras,
> qué garantiza cada componente y qué se degrada si algo falla.

---

## 1. Arquitectura

```text
                         ┌──────────────────────────────┐
 POST /api/v1/orders ───▶│  OrderController (Jakarta)   │
                         └──────────────┬───────────────┘
                                        │
                         ┌──────────────▼───────────────┐
                         │  OrderService                │
                         │  - hash del payload          │
                         │  - idempotencia (DB unique)  │
                         │  - reserva atómica (Lua)     │
                         └───────┬──────────────┬───────┘
                                 │              │
                    ┌────────────▼───┐   ┌──────▼─────────────────────┐
                    │ Redis          │   │ PostgreSQL (transacción)   │
                    │ stock:{sku}    │   │ orders + order_lines       │
                    │ EVAL atómico   │   │ inventory (fuente durable) │
                    └────────────────┘   │ outbox_event               │
                                         └──────────────┬─────────────┘
                                                        │ AFTER COMMIT
                                         ┌──────────────▼─────────────┐
                                         │ OutboxDispatcher           │
                                         │ publisher confirms + retry │
                                         └──────────────┬─────────────┘
                                                        │ order.created
                                         ┌──────────────▼─────────────┐
                                         │ RabbitMQ                   │
                                         │ titan.orders (topic)       │
                                         │ titan.orders.created       │
                                         │ titan.orders.created.dlq   │
                                         └──────────────┬─────────────┘
                                                        │
                                         ┌──────────────▼─────────────┐
                                         │ OrderCreatedConsumer       │
                                         │ - processed_event (dedupe) │
                                         │ - PENDING → CONFIRMED      │
                                         │ - notification             │
                                         └────────────────────────────┘
```

**Componentes**

| Componente | Rol | Por qué |
|---|---|---|
| API Spring Boot | Validación, orquestación, Problem Details | Un único punto de entrada con errores homogéneos |
| PostgreSQL | Verdad durable: pedidos, líneas, stock, outbox, deduplicación | Sobrevive a reinicios y permite auditar |
| Redis | Contador de stock vendible y reserva atómica multi-SKU | Un `DECR` condicional en Lua elimina el *check-then-act* |
| RabbitMQ | Distribución del evento `order.created` | Desacopla confirmación, notificaciones y futuros consumidores |
| Transactional outbox | Garantía de publicación | Evita perder el evento si el broker cae justo tras el commit |
| Consumidor idempotente | Efecto exactamente una vez | `processed_event` + transacción única con la transición |

### Modelo de datos

```text
inventory(sku PK, name, category, unit_price, available_stock, version, updated_at)
orders(id PK, idempotency_key UNIQUE, request_hash, customer_id, status,
       total_amount, currency, created_at, updated_at, version)
order_lines(id PK, order_id FK, sku, quantity, unit_price, line_total)
outbox_event(id PK, aggregate_type, aggregate_id, event_type, payload,
             status, attempts, next_attempt_at, created_at, published_at, last_error)
processed_event(event_id PK, consumer, processed_at)
notification(id PK, order_id FK, type, message, created_at)
```

`orders.status` solo tiene `PENDING` y `CONFIRMED` en este alcance. `version`
es un bloqueo optimista para detectar escrituras concurrentes; las operaciones
de stock usan además un lock pesimista ordenado por SKU para evitar deadlocks.

---

## 2. Crear un pedido, paso a paso

1. El cliente envía `POST /api/v1/orders` con la cabecera **`Idempotency-Key`**
   (8–100 caracteres) y un body validado con Jakarta Validation.
2. Se calcula un SHA-256 del body. Si la clave ya existe en PostgreSQL:
   - mismo hash → `200 OK` + `Idempotent-Replayed: true` con el pedido original;
   - hash distinto → `409 Conflict` (la clave se reutilizó con otro contenido).
3. Se rechazan SKUs duplicados en el mismo pedido y SKUs inexistentes (`404`).
4. Se ejecuta un **script Lua en Redis** que comprueba todos los SKU y descuenta
   todos o ninguno. Si falta stock → `409 Insufficient stock` con
   `sku`, `requested` y `available` en el Problem Details.
5. Se abre una transacción PostgreSQL:
   - bloquea las filas de `inventory` con `SELECT … FOR UPDATE` ordenado por SKU;
   - vuelve a validar y decrementa `available_stock` (fuente durable);
   - inserta `orders` + `order_lines`;
   - inserta el evento `order.created` en `outbox_event`.
6. Si el `INSERT` del pedido choca con la clave única (dos peticiones idénticas
   concurrentes), se libera **nuestra** reserva de Redis y se devuelve el pedido
   ganador. Si falla cualquier otra cosa, también se libera la reserva.
7. Tras el commit, el outbox intenta publicar de inmediato. El evento se marca
   `PUBLISHED` **solo con publisher confirm ACK** y si el mensaje fue ruteable.
   Si el broker no responde, el pedido sigue creado y el scheduler reintenta con
   backoff exponencial (máximo 10 intentos; luego `FAILED` para inspección).
8. El consumidor recibe `order.created`, comprueba `processed_event`, confirma
   el pedido (`PENDING → CONFIRMED`) y escribe una notificación en la misma
   transacción. Una entrega duplicada no repite ninguno de los dos efectos.

---

## 3. Consistencia, idempotencia y concurrencia

### 3.1 Qué es fuente de verdad

- **PostgreSQL es la fuente de verdad durable del stock.** Cada pedido aceptado
  descuenta `inventory.available_stock` dentro de la misma transacción que crea
  el pedido. Si el proceso muere antes del commit, la transacción se revierte.
- **Redis es la puerta rápida de reserva** para que dos instancias de la app no
  puedan sobrevender por un `check-then-act`. El valor `stock:{sku}` representa
  el stock vendible vivo.
- Al arrancar, `InventoryBootstrap` **reconcilia** Redis desde PostgreSQL
  (`SET` por SKU). Esto repara la ventana en la que un proceso murió después de
  reservar en Redis y antes de commitear el pedido. El ajuste de stock hace
  Redis primero (con comprobación atómica de no negativo), luego PostgreSQL, y
  compensa Redis si la transacción durable falla.
- La reconciliación de arranque asume **una instancia activa** (o un arranque
  coordinado). En un despliegue multi-instancia habría que usar `SETNX` al
  arrancar y una reconciliación explícita con lock distribuido. Está documentado
  como límite, no escondido.

### 3.2 Por qué Lua y no un `DECR` aislado

Un pedido puede tener varios SKU. El script `RESERVE_SCRIPT`:

1. recorre `KEYS` y comprueba disponibilidad de **todas** las líneas;
2. solo si todas alcanzan, ejecuta `DECRBY` para cada una;
3. devuelve `OK` o `NO:<índice>:<disponible>`.

Redis ejecuta el script de forma atómica, así que no hay interleaving entre la
comprobación y el descuento, ni siquiera con varias instancias de la API.

### 3.3 Idempotencia de creación

- `idempotency_key` tiene **constraint UNIQUE** en PostgreSQL. No es un `Map`
  en memoria: sobrevive a reinicios y coordina instancias.
- `request_hash` detecta reutilización de clave con otro payload.
- La carrera entre dos peticiones idénticas se resuelve con la constraint: una
  gana, la otra recibe `DataIntegrityViolationException`, libera su reserva y
  consulta al ganador (con un polling acotado por si la transacción ganadora aún
  no es visible). El test `concurrentRequestsWithSameIdempotencyKeyCreateOneOrder`
  lo comprueba con 8 hilos.
- La respuesta de replay es `200`, no `201`, y lleva la cabecera
  `Idempotent-Replayed: true`. Un `201` en replay ocultaría que no se creó nada.

### 3.4 Concurrencia de stock

| Mecanismo | Qué evita |
|---|---|
| Lua atómico en Redis | Sobreventa entre instancias y reservas parciales multi-SKU |
| `SELECT FOR UPDATE` ordenado por SKU | Lost updates y deadlocks en PostgreSQL |
| `UNIQUE(idempotency_key)` | Pedidos duplicados por reintentos del cliente |
| `UNIQUE(order_id, sku)` | Líneas repetidas por bugs de aplicación |
| `processed_event.event_id` PK | Efectos duplicados por redelivery |
| `@Version` | Escrituras concurrentes silenciosas (conflicto → 409) |

El test de concurrencia lanza **30 pedidos simultáneos** contra un stock de 10:
solo 10 deben tener éxito, 20 deben recibir `InsufficientStockException`, el
stock final debe ser 0 y el número de pedidos/eventos/publicaciones debe ser 10.

### 3.5 Eventos: at-least-once + consumidor idempotente

- El outbox se escribe en la misma transacción que el pedido. No hay ventana
  "pedido guardado, evento perdido".
- La publicación usa **publisher confirms** y `mandatory`; un ACK con mensaje no
  ruteable también se considera fallo.
- Los reintentos son con backoff (1, 2, 4, … 60 s), estado `PENDING`, y tras 10
  intentos `FAILED` con `last_error` para operación manual.
- RabbitMQ entrega **al menos una vez**. El consumidor es idempotente por
  `event_id`: la inserción en `processed_event` es la clave primaria; la
  transición del pedido y la notificación se confirman en la misma transacción.
- Mensajes venenosos (pedido inexistente, tipo incorrecto) se rechazan sin
  requeue y terminan en la DLQ. Los fallos transitorios se reintentan 3 veces
  (configuración del listener) antes de ir a la DLQ.
- No se promete "exactly-once" de extremo a extremo; se implementa
  **efectivamente una vez** mediante deduplicación durable.

---

## 4. API

Base: `http://localhost:18080/api/v1`

| Método | Ruta | Descripción | Éxito |
|---|---|---|---|
| `POST` | `/orders` | Crear pedido; requiere `Idempotency-Key` | `201` / replay `200` |
| `GET` | `/orders/{id}` | Consultar pedido y líneas | `200` |
| `GET` | `/inventory` | Listar inventario ordenado por SKU | `200` |
| `POST` | `/inventory/{sku}/adjustments` | Ajuste atómico de stock por delta | `200` |

Los errores usan **RFC 9457 Problem Details** (`application/problem+json`) con
`title`, `status`, `detail` y extensiones útiles (`sku`, `requested`,
`available`, `existingOrderId`, `errors`).

### Crear un pedido

```bash
curl -i -X POST http://localhost:18080/api/v1/orders \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: demo-order-2026-0001' \
  -d '{
        "customerId": "CUST-42",
        "items": [
          {"sku": "TITAN-MOUSE", "quantity": 2},
          {"sku": "TITAN-KEYBOARD", "quantity": 1}
        ]
      }'
```

```http
HTTP/1.1 201 Created
Location: http://localhost:18080/api/v1/orders/6f4a... 
Content-Type: application/json

{
  "id": "6f4a...",
  "customerId": "CUST-42",
  "status": "PENDING",
  "currency": "EUR",
  "totalAmount": 189.70,
  "createdAt": "2026-12-12T18:30:00Z",
  "items": [
    {"sku": "TITAN-KEYBOARD", "quantity": 1, "unitPrice": 89.90, "lineTotal": 89.90},
    {"sku": "TITAN-MOUSE", "quantity": 2, "unitPrice": 49.90, "lineTotal": 99.80}
  ]
}
```

Repetir exactamente la misma petición con la misma clave devuelve `200` y la
cabecera `Idempotent-Replayed: true`, sin descontar stock otra vez. Misma clave
con otro body devuelve `409` con `existingOrderId`.

### Consultar, listar y ajustar

```bash
curl http://localhost:18080/api/v1/orders/6f4a...
curl http://localhost:18080/api/v1/inventory

# +5 unidades de TITAN-MOUSE
curl -X POST http://localhost:18080/api/v1/inventory/TITAN-MOUSE/adjustments \
  -H 'Content-Type: application/json' -d '{"delta": 5}'

# -2 unidades
curl -X POST http://localhost:18080/api/v1/inventory/TITAN-MOUSE/adjustments \
  -H 'Content-Type: application/json' -d '{"delta": -2}'
```

Ejemplo de error de stock:

```json
{
  "type": "about:blank",
  "title": "Insufficient stock",
  "status": 409,
  "detail": "Insufficient stock for TITAN-MOUSE: requested 2, available 1",
  "sku": "TITAN-MOUSE",
  "requested": 2,
  "available": 1
}
```

### Health y métricas

- `GET /actuator/health` — incluye PostgreSQL, Redis y RabbitMQ (el healthcheck
  de Compose usa este endpoint).
- `GET /actuator/metrics/titan.orders.created`, `titan.events.published`,
  `titan.stock.reservations_rejected`, etc.

---

## 5. Cómo ejecutar

### Requisitos

- Docker Engine + Docker Compose v2.
- Si tu usuario no está en el grupo `docker`, o el proceso conserva un grupo
  antiguo: `newgrp docker -c '<comando>'` (sin `sudo`).
- Para `make test-local` / `make it`: JDK 21 y el Maven Wrapper incluido
  (`./mvnw`). **No se usa el Java 8 del sistema.**

### Stack completo

```bash
cd projects/06-titan-order-platform
make up       # copia .env.example -> .env si falta y construye/levanta todo
make wait     # espera a /actuator/health = UP
make smoke    # flujo end-to-end: crear, esperar CONFIRMED, replay idempotente
make logs
make down     # no deja contenedores corriendo
```

Puertos publicados **solo en 127.0.0.1**:

| Servicio | Puerto host | Variable |
|---|---|---|
| API | **18080** → 8080 | `TITAN_HTTP_PORT` |
| PostgreSQL | **15432** → 5432 | `TITAN_DB_PORT` |
| Redis | **16379** → 6379 | `TITAN_REDIS_PORT` |
| RabbitMQ management | **15672** → 15672 | `TITAN_RABBIT_MGMT_PORT` |
| RabbitMQ AMQP | **15673** → 5672 | `TITAN_RABBIT_AMQP_PORT` |

Credenciales de desarrollo en `.env` (generado desde `.env.example`):

```text
POSTGRES_DB=titan
POSTGRES_USER=titan
POSTGRES_PASSWORD=titan_dev_password
RABBITMQ_USER=titan
RABBITMQ_PASSWORD=titan_dev_password
```

RabbitMQ management: <http://localhost:15672> con `titan` / `titan_dev_password`.

La app recibe configuración por entorno (`TITAN_DB_URL`, `TITAN_DB_USER`,
`TITAN_DB_PASSWORD`, `TITAN_REDIS_HOST`, `TITAN_REDIS_PORT`,
`TITAN_RABBITMQ_HOST`, `TITAN_RABBITMQ_PORT`, `TITAN_RABBITMQ_USER`,
`TITAN_RABBITMQ_PASSWORD`, `TITAN_HTTP_PORT`,
`TITAN_STOCK_RECONCILE_ON_STARTUP`). Los valores por defecto de
`application.yml` apuntan a los puertos host no estándar, por lo que la app
también puede correr fuera de Compose contra el stack levantado.

### Tests

```bash
make test        # obligatorio: compila y corre `mvn test` en maven:3.9-eclipse-temurin-21
make test-local  # alternativa sin Docker: requiere un JDK 21 completo (con javac) + ./mvnw
make it          # verify + Testcontainers (Redis real) dentro de Maven/JDK 21 + socket Docker
make it-local    # alternativa con Testcontainers usando un JDK 21 completo local
```

`make test` monta el proyecto en `/workspace` y una caché Maven en el volumen
`titan_m2`. No requiere PostgreSQL, Redis ni RabbitMQ: los tests de integración
usan H2 en modo PostgreSQL y dobles en memoria (`InMemoryStockStore`,
`RecordingEventPublisher`). Solo el IT opcional de Testcontainers levanta Redis.

En Linux, `make it` comparte el socket Docker con el contenedor Maven y añade
`--network host` para que Testcontainers alcance el puerto aleatorio de Redis.
La app de test se ejecuta en el JDK 21 de la imagen, nunca en el Java 8 del
sistema.

---

## 6. Tests

| Clase | Tipo | Qué demuestra |
|---|---|---|
| `OrderServiceIntegrationTest` | Spring Boot + H2 + dobles | Creación, totales, reserva de stock, idempotencia, replay, conflicto de payload, stock insuficiente, all-or-nothing multi-SKU, SKU desconocido/duplicado, **30 hilos sin sobreventa**, **8 hilos con la misma clave = 1 pedido**, outbox retry/backoff |
| `InventoryServiceIntegrationTest` | Spring Boot + H2 + dobles | Listado, ajuste positivo/negativo, rechazo de stock negativo, delta 0, SKU inexistente, **12 ajustes concurrentes sin lost updates** |
| `OrderControllerTest` | MockMvc (`@WebMvcTest`) | `201` + `Location`, replay `200`, validación Jakarta, header obligatorio y longitud, Problem Details `409/404/400`, JSON malformado, inventario |
| `OrderCreatedConsumerIntegrationTest` | Spring Boot + H2 | Confirmación `PENDING → CONFIRMED`, notificación única, **entrega duplicada idempotente**, pedido inexistente/tipo inválido a DLQ (sin requeue) |
| `RedisStockStoreIT` | Testcontainers (opcional) | Scripts Lua reales: all-or-nothing, release, ajuste sin negativos, 25 reservas concurrentes contra stock 10 |

### Resultado real de esta entrega

Ejecutado el **2026-12-12** en este entorno:

```text
make test  ->  docker run ... maven:3.9-eclipse-temurin-21 mvn -B -ntp test
BUILD SUCCESS
Tests run: 38, Failures: 0, Errors: 0, Skipped: 0
  - OrderServiceIntegrationTest ......... 12
  - InventoryServiceIntegrationTest ...... 6
  - OrderCreatedConsumerIntegrationTest .. 4
  - OrderControllerTest ................. 16
Total time: 17.285 s con `make test` (caché Maven caliente; la primera ejecución descarga dependencias)
```

```text
make it  ->  docker run ... mvn -B -ntp verify (Testcontainers, socket Docker, --network host)
BUILD SUCCESS
Tests: 38 unitarios + 5 IT de Redis = 43, 0 fallos, 0 errores
RedisStockStoreIT: 5/5 (Redis 7.4-alpine real)
Total time: 27.553 s
```

También se levantó el stack completo con Compose y se ejecutó `make smoke`:
PostgreSQL 16.16 aplicó Flyway V1+V2, Redis 7.4.12 reconcilió 8 SKUs, RabbitMQ
3.13 creó exchange/cola/DLQ, la API creó el pedido con `201`, el consumidor lo
dejó en `CONFIRMED`, el replay devolvió `200` con `Idempotent-Replayed: true`,
y PostgreSQL y Redis terminaron con el mismo stock. Los errores reales
comprobados por HTTP fueron `409` de stock (`Problem Details` con `sku`,
`requested`, `available`), `409` de idempotencia y `400` de validación/UUID;
el `404` de pedido desconocido está cubierto por MockMvc. La cola quedó con 0
mensajes pendientes.

Los tests no requieren Java 8: el `pom.xml` fija `java.version=21` y el comando
Docker usa `maven:3.9-eclipse-temurin-21`.

---

## 7. Decisiones y trade-offs

1. **Redis no es la fuente de verdad del stock.** Es la puerta atómica. El
   stock durable vive en PostgreSQL, que también permite recuperar el sistema
   tras un fallo. El precio es una escritura dual; se mitiga con compensación y
   reconciliación de arranque.
2. **Outbox en vez de publicar dentro de la transacción.** Publicar a RabbitMQ
   dentro de una transacción de base de datos no es atómico. El outbox convierte
   "crear pedido" y "emitir evento" en una sola escritura local, y la entrega
   pasa a ser un problema de reintento idempotente.
3. **Publisher confirms bloqueantes con timeout de 5 s.** Preferible a marcar
   `PUBLISHED` con un simple `convertAndSend` que pudo no haber llegado al
   broker. El primer intento ocurre en el hilo de la petición tras el commit:
   en el camino feliz añade milisegundos; si el broker no responde, la creación
   sigue devolviendo `201` cuando expira el timeout y el evento queda `PENDING`
   para el scheduler. El trade-off es latencia acotada en el camino degradado;
   mover ese primer intento a un worker dedicado es el siguiente paso natural.
4. **Replay `200` en lugar de `201`.** Semántica HTTP honesta: no se creó un
   recurso nuevo.
5. **Hash del payload, no comparación de objetos.** Detecta reutilización de
   clave con contenido distinto sin guardar el body completo, y es estable ante
   el orden de serialización del record.
6. **Bloqueo pesimista en el stock durable.** El volumen de este proyecto no
   justifica una cola de comandos ni un event sourcing completo; el lock hace el
   invariante evidente y los tests de concurrencia lo verifican.
7. **H2 en modo PostgreSQL para tests.** Los tests son rápidos y herméticos. El
   riesgo de deriva SQL se acota usando SQL estándar en Flyway y un IT opcional
   con Redis real; no se afirma que H2 sustituya a PostgreSQL en producción.

### Límites conocidos

- **Una sola instancia para la reconciliación de arranque.** En multi-instancia
  habría que coordinarla (lock distribuido o `SETNX` + job de reconciliación).
- **Ventana de fuga de reserva:** si el proceso muere entre el `EVAL` de Redis y
  el commit de PostgreSQL, el stock queda descontado en Redis hasta el próximo
  arranque que reconcilie. Es una ventana pequeña y auto-reparable, no una
  garantía de cero pérdidas; se documenta en vez de ocultarla.
- **Sin autenticación ni TLS.** Es un entorno local de portfolio. Puertos
  ligados a loopback y credenciales de desarrollo. Antes de exponerlo haría
  falta API gateway/OAuth2, TLS, rotación de secretos y rate limiting.
- **No hay endpoint de cancelación ni devolución.** Su ausencia mantiene el
  alcance pequeño; el modelo de estados está preparado para añadirlo con otro
  evento y una transición explícita.
- **Outbox de un solo publicador.** `claim` evita el doble envío normal, pero un
  crash entre `SENDING` y el ACK puede duplicar el mensaje; el consumidor lo
  deduplica. En producción se añadiría particionado y limpieza/archivado de la
  tabla.
- **Testcontainers no cubre PostgreSQL/RabbitMQ.** El IT opcional solo valida
  los scripts Lua contra Redis real. La cobertura de PostgreSQL queda en H2 +
  SQL estándar y revisión; se indica como límite, no como equivalencia.
- **Observabilidad básica:** Actuator + contadores Micrometer. No hay trazas
  distribuidas (OpenTelemetry) ni dashboards; son siguientes pasos naturales.

---

## 8. Estructura

```text
06-titan-order-platform/
├── Dockerfile
├── Makefile
├── README.md
├── docker-compose.yml
├── .env.example
├── pom.xml
├── mvnw / mvnw.cmd / .mvn/wrapper/
├── scripts/smoke.sh
└── src/
    ├── main/java/com/portfolio/titan/
    │   ├── api/            controladores, DTOs y Problem Details
    │   ├── config/         Rabbit, scheduling, bootstrap de inventario
    │   ├── domain/         entidades y repositorios JPA
    │   ├── messaging/      publicador Rabbit con confirms
    │   ├── metrics/        contadores Micrometer
    │   ├── service/        casos de uso, outbox y consumidor
    │   └── stock/          puerto StockStore + implementación Redis/Lua
    ├── main/resources/
    │   ├── application.yml
    │   └── db/migration/   Flyway V1 (esquema) + V2 (8 SKUs)
    └── test/java/          tests JUnit 5, H2, dobles y Testcontainers opcional
```

---

## 9. Estado de ejecución

Ejecutado y verificado en este entorno:

- `make test` dentro de Docker (`maven:3.9-eclipse-temurin-21`, JDK 21):
  **38/38 tests, BUILD SUCCESS**.
- `mvn verify` con Testcontainers y Redis real: **5/5 IT, BUILD SUCCESS**.
- `docker compose config`: válido.
- Stack completo levantado: Postgres, Redis, RabbitMQ y app con healthchecks
  `healthy`; Flyway aplicó dos migraciones; `make smoke` creó, confirmó y
  reprodujo un pedido; consultas SQL y Redis confirmaron stock consistente y
  outbox `PUBLISHED`; la cola quedó a 0. Después se ejecutó `docker compose
  down -v`: **no quedaron contenedores TITAN en ejecución**.

Nota de entorno (no afecta al diseño): el disco raíz de esta máquina estaba al
100% (ext4 con bloques reservados), así que el arranque inicial falló con
`No space left on device` en los directorios de datos y en `/tmp`. Para validar
el stack se usó un **override temporal fuera del repositorio** que monta
`/var/lib/postgresql/data`, `/data`, `/var/lib/rabbitmq` y `/tmp` en tmpfs y
desactiva solo el `DiskSpaceHealthIndicator`. El `docker-compose.yml` del repo
no incluye esos ajustes; en una máquina con espacio libre funcionan los
volúmenes nombrados normales. Los tests no se vieron afectados porque corren
con H2 y dobles en memoria.

No ejecutado / fuera de alcance:

- TLS, autenticación de API, OAuth2 y rate limiting.
- Despliegue multi-instancia (la reconciliación de arranque asume un escritor).
- Carga sostenida más allá de los tests de concurrencia de 8–30 hilos.
- Trazas distribuidas; solo Actuator + contadores Micrometer.

Este README distingue explícitamente lo ejecutado de lo no ejecutado. Las
secciones anteriores describen el diseño implementado, no promesas de
producción.
