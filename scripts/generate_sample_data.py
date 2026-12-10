"""Generate sample_data/sales.csv and sample_data/customers.csv (seeded, reproducible).

The data includes a few deliberate problems so the anomaly and data quality
features have something to find: extreme quantities, refunds, duplicates, missing regions.
"""
from pathlib import Path

import numpy as np
import pandas as pd

OUT = Path(__file__).resolve().parent.parent / "sample_data"
rng = np.random.default_rng(42)

REGIONS = ["North", "South", "East", "West"]
REGION_WEIGHTS = [0.22, 0.18, 0.35, 0.25]
PRODUCTS = {
    # product: (category, unit price, popularity weight)
    "Laptop Pro 14": ("Electronics", 1299.0, 0.10),
    "Wireless Mouse": ("Accessories", 29.0, 0.16),
    "Mechanical Keyboard": ("Accessories", 89.0, 0.12),
    "4K Monitor": ("Electronics", 449.0, 0.09),
    "USB-C Dock": ("Accessories", 119.0, 0.08),
    "Noise Cancelling Headphones": ("Audio", 249.0, 0.09),
    "Bluetooth Speaker": ("Audio", 79.0, 0.07),
    "Webcam HD": ("Accessories", 59.0, 0.06),
    "Office Chair": ("Furniture", 329.0, 0.07),
    "Standing Desk": ("Furniture", 599.0, 0.05),
    "Smart Lamp": ("Home", 45.0, 0.01),
    "Desk Organiser": ("Home", 24.0, 0.01),
}
SEGMENTS = ["Enterprise", "SMB", "Consumer"]
COUNTRIES = ["United Kingdom", "Germany", "France", "India", "United States"]
PREFIXES = ["Northwind", "Bluebird", "Ironwood", "Harbor", "Summit", "Lumen", "Cedar", "Atlas", "Orbit", "Pioneer"]
SUFFIXES = ["Trading", "Systems", "Retail", "Labs", "Logistics", "Studios"]


def make_customers(n: int = 120) -> pd.DataFrame:
    names = [f"{PREFIXES[i % len(PREFIXES)]} {SUFFIXES[(i // len(PREFIXES)) % len(SUFFIXES)]}" for i in range(n)]
    signup = pd.to_datetime("2023-01-01") + pd.to_timedelta(rng.integers(0, 700, n), unit="D")
    return pd.DataFrame(
        {
            "customer_id": [f"C{1000 + i}" for i in range(n)],
            "customer_name": names,
            "segment": rng.choice(SEGMENTS, n, p=[0.2, 0.4, 0.4]),
            "country": rng.choice(COUNTRIES, n, p=[0.35, 0.15, 0.15, 0.2, 0.15]),
            "signup_date": signup.strftime("%Y-%m-%d"),
        }
    )


def make_sales(customers: pd.DataFrame, n: int = 1800) -> pd.DataFrame:
    names = list(PRODUCTS)
    weights = np.array([PRODUCTS[p][2] for p in names])
    weights = weights / weights.sum()
    products = rng.choice(names, n, p=weights)
    dates = pd.to_datetime("2024-01-01") + pd.to_timedelta(rng.integers(0, 730, n), unit="D")
    # Mild seasonality: more orders in Q4.
    keep = rng.random(n) < np.where(dates.month >= 10, 1.0, 0.8)
    dates, products = dates[keep], products[keep]
    m = len(dates)

    # A handful of customers drive most revenue.
    cust_w = rng.pareto(1.5, len(customers)) + 0.2
    cust_w = cust_w / cust_w.sum()
    cust_ids = rng.choice(customers["customer_id"], m, p=cust_w)

    qty = rng.integers(1, 9, m)
    unit_price = np.array([PRODUCTS[p][1] for p in products]) * rng.uniform(0.97, 1.03, m)
    discount = rng.choice([0, 0, 0, 0.05, 0.1, 0.15], m)
    df = pd.DataFrame(
        {
            "order_id": [f"O{10000 + i}" for i in range(m)],
            "order_date": dates.strftime("%Y-%m-%d"),
            "region": rng.choice(REGIONS, m, p=REGION_WEIGHTS),
            "product": products,
            "category": [PRODUCTS[p][0] for p in products],
            "customer_id": cust_ids,
            "quantity": qty,
            "unit_price": unit_price.round(2),
            "discount": discount,
        }
    )
    df["revenue"] = (df["quantity"] * df["unit_price"] * (1 - df["discount"])).round(2)
    df = df.sort_values("order_date").reset_index(drop=True)

    # Inject anomalies and quality problems.
    for i in rng.choice(len(df), 4, replace=False):
        df.loc[i, "quantity"] = int(rng.integers(150, 400))  # bulk order outliers
        df.loc[i, "revenue"] = round(df.loc[i, "quantity"] * df.loc[i, "unit_price"], 2)
    for i in rng.choice(len(df), 3, replace=False):
        df.loc[i, "revenue"] = -abs(df.loc[i, "revenue"])  # refunds booked as negative revenue
    df.loc[rng.choice(len(df), 25, replace=False), "region"] = np.nan
    df = pd.concat([df, df.sample(6, random_state=1)], ignore_index=True)  # duplicate rows
    return df


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    customers = make_customers()
    sales = make_sales(customers)
    customers.to_csv(OUT / "customers.csv", index=False)
    sales.to_csv(OUT / "sales.csv", index=False)
    print(f"sales.csv: {len(sales)} rows, customers.csv: {len(customers)} rows -> {OUT}")
