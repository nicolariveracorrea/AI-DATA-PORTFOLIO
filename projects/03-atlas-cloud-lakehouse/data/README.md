# Datos sintéticos ATLAS

Dataset pequeño y determinista para ejercitar el pipeline sin AWS ni datos personales. Generado con `random.Random(20261212)` por `scripts/generate_synthetic.py`.

## Archivos

| Archivo | Líneas | Propósito |
|---------|--------|-----------|
| `raw/orders_2026-12-01.jsonl` | 24 | Pedidos, correcciones y un defecto |
| `raw/orders_2026-12-02.jsonl` | 24 | Pedidos, correcciones y un defecto |
| `raw/orders_2026-12-03.jsonl` | 24 | Pedidos, correcciones y un defecto |
| `raw/orders_2026-12-04_edge.jsonl` | 8 | 2 válidos, 5 inválidos y 1 JSON malformado |
| **Total** | **80** | 79 JSON parseables + 1 línea corrupta |

Cada archivo diario contiene 20 pedidos base, 2 correcciones del mismo `order_id` con `updated_at` posterior, 1 duplicado exacto y 1 pedido inválido. El archivo edge añade casos de borde.

## Campos

```json
{
  "order_id": "ORD-100001",
  "customer_id": "CUST-0001",
  "order_ts": "2026-12-01T10:15:00Z",
  "status": "paid",
  "product_id": "PROD-1001",
  "category": "electronics",
  "quantity": "2",
  "unit_price": "129.99",
  "currency": "USD",
  "channel": "web",
  "updated_at": "2026-12-01T10:16:00Z"
}
```

`customer_id` es un identificador pseudónimo; no hay nombres, emails, teléfonos, direcciones ni datos de pago. Los IDs cumplen los patrones del contrato (`ORD-`, `CUST-`, `PROD-`).

## Defectos intencionados

- cantidad negativa y cantidad fuera de rango;
- estado no permitido (`refunded`);
- `customer_id` vacío;
- timestamp imposible (`2026-13-40T...`);
- precio con tres decimales (`19.999`);
- fecha futura (2099);
- moneda no soportada (`XYZ`);
- `product_id` con formato inválido;
- línea JSON truncada.

También hay correcciones válidas y duplicados exactos para probar la deduplicación.

## Resultado esperado del pipeline puro

```text
input_rows               80
parsed_rows              79
malformed_json_rows       1
duplicate_rows_removed    9
valid_orders             62
quarantined_rows          9
gold_rows                18
billable_orders          45
units_sold              151
gross_revenue_cents  3565241
dataset_sha256 ad425a6676757d8e6837ac782a8375e008f590ed6762b2061f793a505d237927
```

El check `quarantine_ratio` da WARN (11,25 % > 10 %) a propósito; los checks de corrección dan PASS. Si se cambian los datos, actualizar los tests y este README.

## Regenerar

```bash
python3 scripts/generate_synthetic.py
python3 scripts/run_local.py --engine pure --input data/raw --output .local/atlas --clean
make test
```

No editar los JSONL a mano si se quiere conservar la reproducibilidad; modificar el generador y volver a ejecutarlo.
