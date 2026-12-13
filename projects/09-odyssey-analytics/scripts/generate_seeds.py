#!/usr/bin/env python3
"""Genera los seeds sintéticos de ODYSSEY de forma determinista.

El dataset simula un e-commerce multicanal con tres años de historia
(2024-01-01 a 2026-12-10). No contiene datos reales ni PII: nombres,
emails y direcciones son ficticios.

Uso:
    python3 scripts/generate_seeds.py

Salida:
    odyssey/seeds/raw_customers.csv
    odyssey/seeds/raw_products.csv
    odyssey/seeds/raw_orders.csv
    odyssey/seeds/raw_order_lines.csv
    odyssey/seeds/raw_dates.csv
"""

from __future__ import annotations

import csv
import random
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

SEED = 20261212
START_DATE = date(2024, 1, 1)
END_DATE = date(2026, 12, 10)
DATES_END = date(2026, 12, 31)
N_CUSTOMERS = 1_000
N_PRODUCTS = 250
N_ORDERS = 6_500
OUTPUT_DIR = Path(__file__).resolve().parents[1] / "odyssey" / "seeds"

RNG = random.Random(SEED)

FIRST_NAMES = [
    "Lucía", "Mateo", "Sofía", "Hugo", "Valeria", "Martín", "Camila", "Diego",
    "Elena", "Pablo", "Clara", "Álvaro", "Nadia", "Iván", "Julia", "Sergio",
    "Alba", "Adrián", "Noa", "Bruno", "Carmen", "Javier", "Paula", "Raúl",
    "Marta", "Andrés", "Irene", "Carlos", "Sara", "Miguel", "Laura", "Daniel",
    "Ana", "Gonzalo", "Teresa", "Rubén", "Marina", "Óscar", "Cristina", "Jorge",
]
LAST_NAMES = [
    "García", "Martínez", "López", "Sánchez", "Pérez", "Gómez", "Fernández",
    "Ruiz", "Díaz", "Moreno", "Muñoz", "Álvarez", "Romero", "Alonso", "Gutiérrez",
    "Navarro", "Torres", "Domínguez", "Vázquez", "Ramos", "Gil", "Ramírez",
    "Serrano", "Blanco", "Molina", "Morales", "Suárez", "Ortega", "Delgado",
    "Castro", "Ortiz", "Rubio", "Marín", "Sanz", "Iglesias", "Medina",
]

COUNTRIES = {
    "ES": ["Madrid", "Barcelona", "Valencia", "Sevilla", "Bilbao", "Málaga", "Zaragoza"],
    "MX": ["Ciudad de México", "Guadalajara", "Monterrey", "Puebla", "Querétaro"],
    "AR": ["Buenos Aires", "Córdoba", "Rosario", "Mendoza", "La Plata"],
    "CO": ["Bogotá", "Medellín", "Cali", "Barranquilla", "Cartagena"],
    "CL": ["Santiago", "Valparaíso", "Concepción", "Antofagasta"],
    "PE": ["Lima", "Arequipa", "Trujillo", "Cusco"],
}
COUNTRY_WEIGHTS = [0.38, 0.20, 0.15, 0.12, 0.08, 0.07]
SEGMENTS = ["Consumer", "Corporate", "Home Office"]
SEGMENT_WEIGHTS = [0.66, 0.22, 0.12]

CATALOG = {
    "Electronics": {
        "subcategories": ["Audio", "Wearables", "Computing", "Smart Home"],
        "price_range": (49.0, 899.0),
        "margin_range": (0.32, 0.48),
        "words": ["Aurora", "Pulse", "Nova", "Vertex", "Echo", "Flux"],
        "items": ["Auriculares", "Reloj inteligente", "Teclado", "Altavoz", "Monitor", "Cámara"],
    },
    "Home": {
        "subcategories": ["Kitchen", "Decor", "Bedroom", "Lighting"],
        "price_range": (18.0, 260.0),
        "margin_range": (0.42, 0.62),
        "words": ["Nordic", "Terra", "Lumen", "Casa", "Aura"],
        "items": ["Cafetera", "Lámpara", "Juego de sábanas", "Sartén", "Jarrón", "Manta"],
    },
    "Sports": {
        "subcategories": ["Fitness", "Outdoor", "Cycling", "Running"],
        "price_range": (15.0, 340.0),
        "margin_range": (0.38, 0.55),
        "words": ["Trail", "Peak", "Motion", "Aero", "Flex"],
        "items": ["Mancuernas", "Mochila", "Bicicleta de interior", "Zapatillas", "Esterilla", "Botella"],
    },
    "Beauty": {
        "subcategories": ["Skincare", "Haircare", "Fragrance", "Makeup"],
        "price_range": (9.0, 95.0),
        "margin_range": (0.55, 0.72),
        "words": ["Botanic", "Glow", "Pure", "Ritual", "Silk"],
        "items": ["Sérum", "Champú", "Perfume", "Paleta", "Crema", "Aceite"],
    },
    "Fashion": {
        "subcategories": ["Outerwear", "Footwear", "Accessories", "Basics"],
        "price_range": (14.0, 190.0),
        "margin_range": (0.45, 0.65),
        "words": ["Atelier", "Urban", "Linen", "Mono", "Savile"],
        "items": ["Chaqueta", "Zapatillas", "Bolso", "Camiseta", "Bufanda", "Pantalón"],
    },
}
CATEGORY_WEIGHTS = [0.30, 0.22, 0.20, 0.16, 0.12]
CHANNELS = ["web", "mobile", "store"]
CHANNEL_WEIGHTS = [0.55, 0.30, 0.15]
DISCOUNTS = [0.0, 0.0, 0.0, 0.05, 0.10, 0.15, 0.20, 0.25]
TAX_PCT = 0.21
MONTH_NAMES = [
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
]
MONTH_SHORT = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
DAY_NAMES = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
CITIES_BY_COUNTRY = COUNTRIES


def money(value: float | Decimal) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def slug(text: str) -> str:
    replacements = {
        "á": "a", "é": "e", "í": "i", "ó": "o", "ú": "u", "ñ": "n", "ü": "u",
    }
    out = "".join(replacements.get(ch, ch) for ch in text.lower())
    return "".join(ch for ch in out if ch.isalnum()) or "cliente"


@dataclass(frozen=True)
class Customer:
    customer_id: str
    first_name: str
    last_name: str
    email: str
    country: str
    city: str
    segment: str
    signup_date: date
    is_active: bool


@dataclass(frozen=True)
class Product:
    product_id: str
    product_name: str
    category: str
    subcategory: str
    unit_cost: Decimal
    unit_price: Decimal
    launch_date: date
    is_active: bool


def build_customers() -> list[Customer]:
    customers: list[Customer] = []
    used_emails: set[str] = set()
    for i in range(1, N_CUSTOMERS + 1):
        first = RNG.choice(FIRST_NAMES)
        last = RNG.choice(LAST_NAMES)
        country = RNG.choices(list(CITIES_BY_COUNTRY), weights=COUNTRY_WEIGHTS, k=1)[0]
        city = RNG.choice(CITIES_BY_COUNTRY[country])
        segment = RNG.choices(SEGMENTS, weights=SEGMENT_WEIGHTS, k=1)[0]

        # Alta escalonada: la base temprana sostiene 2024 y crece en 2025-2026.
        signup_bucket = RNG.choices(
            [date(2023, 6, 1), date(2024, 1, 1), date(2025, 1, 1), date(2026, 1, 1)],
            weights=[0.50, 0.28, 0.15, 0.07],
            k=1,
        )[0]
        if signup_bucket == date(2023, 6, 1):
            signup = signup_bucket + timedelta(days=RNG.randint(0, 213))
        elif signup_bucket == date(2024, 1, 1):
            signup = signup_bucket + timedelta(days=RNG.randint(0, 365))
        elif signup_bucket == date(2025, 1, 1):
            signup = signup_bucket + timedelta(days=RNG.randint(0, 364))
        else:
            signup = signup_bucket + timedelta(days=RNG.randint(0, 303))

        base = f"{slug(first)}.{slug(last)}"
        email = f"{base}@example.com"
        suffix = 2
        while email in used_emails:
            email = f"{base}{suffix}@example.com"
            suffix += 1
        used_emails.add(email)

        customers.append(
            Customer(
                customer_id=f"CUST-{i:05d}",
                first_name=first,
                last_name=last,
                email=email,
                country=country,
                city=city,
                segment=segment,
                signup_date=signup,
                is_active=RNG.random() > 0.08,
            )
        )
    return customers


def build_products() -> list[Product]:
    products: list[Product] = []
    categories = list(CATALOG)
    for i in range(1, N_PRODUCTS + 1):
        category = RNG.choices(categories, weights=CATEGORY_WEIGHTS, k=1)[0]
        spec = CATALOG[category]
        subcategory = RNG.choice(spec["subcategories"])
        word = RNG.choice(spec["words"])
        item = RNG.choice(spec["items"])
        low, high = spec["price_range"]
        price = money(RNG.uniform(low, high) + 0.99)
        margin_low, margin_high = spec["margin_range"]
        margin = Decimal(str(RNG.uniform(margin_low, margin_high)))
        cost = money(price * (Decimal("1") - margin))
        launch = date(2022, 1, 1) + timedelta(days=RNG.randint(0, 1_400))
        products.append(
            Product(
                product_id=f"PROD-{i:03d}",
                product_name=f"{word} {item} {RNG.choice(['Pro', 'Plus', 'Lite', 'Max', 'One'])}",
                category=category,
                subcategory=subcategory,
                unit_cost=cost,
                unit_price=price,
                launch_date=launch,
                is_active=RNG.random() > 0.06,
            )
        )
    return products


def seasonal_weight(day: date) -> float:
    month_factor = {
        1: 0.82, 2: 0.88, 3: 0.95, 4: 0.98, 5: 1.00, 6: 1.02,
        7: 1.08, 8: 0.92, 9: 0.96, 10: 1.02, 11: 1.35, 12: 1.45,
    }[day.month]
    weekday_factor = 1.18 if day.weekday() >= 5 else 1.0
    return month_factor * weekday_factor


def weighted_order_dates() -> list[date]:
    all_days = [
        START_DATE + timedelta(days=offset)
        for offset in range((END_DATE - START_DATE).days + 1)
    ]
    weights = [seasonal_weight(day) for day in all_days]
    dates = RNG.choices(all_days, weights=weights, k=N_ORDERS)
    return sorted(dates)


def order_status(day: date) -> str:
    days_ago = (END_DATE - day).days
    if days_ago <= 45:
        r = RNG.random()
        if r < 0.66:
            return "completed"
        if r < 0.86:
            return "pending"
        if r < 0.93:
            return "cancelled"
        return "refunded"
    r = RNG.random()
    if r < 0.89:
        return "completed"
    if r < 0.93:
        return "refunded"
    return "cancelled"


def shipping_cost(channel: str, subtotal: Decimal) -> Decimal:
    if channel == "store" or subtotal >= 80:
        return money(0)
    if channel == "mobile":
        return money(3.95 if subtotal < 40 else 2.95)
    return money(5.95 if subtotal < 40 else 4.95)


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    customers = build_customers()
    products = build_products()
    active_products = [p for p in products if p.is_active]

    # 25 clientes quedan como prospectos sin pedidos: casos borde para el modelo.
    no_orders = {c.customer_id for c in RNG.sample(customers, 25)}
    eligible = [c for c in customers if c.customer_id not in no_orders]

    order_dates = weighted_order_dates()
    orders: list[dict[str, object]] = []
    lines: list[dict[str, object]] = []
    line_number = 0

    for n, order_day in enumerate(order_dates, start=1):
        candidates = [c for c in eligible if c.signup_date <= order_day]
        customer = RNG.choice(candidates)
        channel = RNG.choices(CHANNELS, weights=CHANNEL_WEIGHTS, k=1)[0]
        status = order_status(order_day)
        n_lines = RNG.choices([1, 2, 3, 4], weights=[0.30, 0.43, 0.20, 0.07], k=1)[0]
        chosen = RNG.sample(active_products, k=n_lines)

        subtotal = Decimal("0.00")
        for product in chosen:
            qty = RNG.choices([1, 2, 3, 4, 5], weights=[0.55, 0.27, 0.11, 0.05, 0.02], k=1)[0]
            if customer.segment == "Corporate":
                discount = RNG.choices(DISCOUNTS, weights=[0.22, 0.15, 0.10, 0.10, 0.15, 0.12, 0.10, 0.06], k=1)[0]
            else:
                discount = RNG.choices(DISCOUNTS, weights=[0.42, 0.20, 0.10, 0.08, 0.08, 0.06, 0.04, 0.02], k=1)[0]
            unit_price = product.unit_price
            gross = money(Decimal(qty) * unit_price)
            subtotal += gross * (Decimal("1") - Decimal(str(discount)))
            line_number += 1
            lines.append(
                {
                    "order_line_id": f"LINE-{line_number:07d}",
                    "order_id": f"ORD-{n:06d}",
                    "product_id": product.product_id,
                    "quantity": qty,
                    "unit_price": unit_price,
                    "discount_pct": f"{discount:.2f}",
                    "tax_pct": f"{TAX_PCT:.2f}",
                }
            )

        orders.append(
            {
                "order_id": f"ORD-{n:06d}",
                "customer_id": customer.customer_id,
                "order_date": order_day.isoformat(),
                "order_status": status,
                "channel": channel,
                "shipping_cost": shipping_cost(channel, money(subtotal)),
                "currency": "EUR",
            }
        )

    with (OUTPUT_DIR / "raw_customers.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(Customer.__dataclass_fields__))
        writer.writeheader()
        for customer in customers:
            writer.writerow(
                {
                    "customer_id": customer.customer_id,
                    "first_name": customer.first_name,
                    "last_name": customer.last_name,
                    "email": customer.email,
                    "country": customer.country,
                    "city": customer.city,
                    "segment": customer.segment,
                    "signup_date": customer.signup_date.isoformat(),
                    "is_active": str(customer.is_active).lower(),
                }
            )

    with (OUTPUT_DIR / "raw_products.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(Product.__dataclass_fields__))
        writer.writeheader()
        for product in products:
            writer.writerow(
                {
                    "product_id": product.product_id,
                    "product_name": product.product_name,
                    "category": product.category,
                    "subcategory": product.subcategory,
                    "unit_cost": product.unit_cost,
                    "unit_price": product.unit_price,
                    "launch_date": product.launch_date.isoformat(),
                    "is_active": str(product.is_active).lower(),
                }
            )

    with (OUTPUT_DIR / "raw_orders.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(orders[0]))
        writer.writeheader()
        writer.writerows(orders)

    with (OUTPUT_DIR / "raw_order_lines.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(lines[0]))
        writer.writeheader()
        writer.writerows(lines)

    date_rows = []
    current = START_DATE
    while current <= DATES_END:
        iso = current.isocalendar()
        month_start = current.replace(day=1)
        date_rows.append(
            {
                "date_key": current.strftime("%Y%m%d"),
                "date_day": current.isoformat(),
                "year": current.year,
                "quarter": (current.month - 1) // 3 + 1,
                "month": current.month,
                "month_name": MONTH_NAMES[current.month - 1],
                "month_short": MONTH_SHORT[current.month - 1],
                "year_month": current.strftime("%Y-%m"),
                "month_start_date": month_start.isoformat(),
                "day_of_month": current.day,
                "day_of_week": current.weekday() + 1,
                "day_name": DAY_NAMES[current.weekday()],
                "is_weekend": str(current.weekday() >= 5).lower(),
                "week_of_year": iso.week,
            }
        )
        current += timedelta(days=1)

    with (OUTPUT_DIR / "raw_dates.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(date_rows[0]))
        writer.writeheader()
        writer.writerows(date_rows)

    completed = [order for order in orders if order["order_status"] == "completed"]
    status_counts = Counter(str(order["order_status"]) for order in orders)
    print(f"Seeds escritos en {OUTPUT_DIR}")
    print(f"  customers: {len(customers):,} (sin pedidos: {len(no_orders)})")
    print(f"  products:  {len(products):,}")
    print(f"  orders:    {len(orders):,} ({len(completed):,} completed)")
    print(f"  lines:     {len(lines):,}")
    print(f"  dates:     {len(date_rows):,}")
    print(f"  rango:     {START_DATE} -> {END_DATE}")
    print(f"  estados:   {dict(status_counts)}")
    print(f"  capital:   {sum(1 for p in products if p.is_active)} productos activos")


if __name__ == "__main__":
    main()
