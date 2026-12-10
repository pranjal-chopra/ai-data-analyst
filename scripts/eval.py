"""Tiny evaluation harness: ask a running server questions whose answers are known.

Usage:
    python scripts/eval.py                      # defaults to http://localhost:8000
    python scripts/eval.py http://host:8000

Ground truth is computed with pandas from sample_data/, then compared with the
text and SQL result the assistant returns. Exit code is the number of failures.
"""
import sys
import uuid
from pathlib import Path

import httpx
import pandas as pd

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
DATA = Path(__file__).resolve().parent.parent / "sample_data"
sales = pd.read_csv(DATA / "sales.csv")
customers = pd.read_csv(DATA / "customers.csv")

top_region = sales.groupby("region")["revenue"].sum().idxmax()
top_customer = (
    sales.groupby("customer_id")["revenue"].sum().idxmax()
)
top_customer_name = customers.set_index("customer_id").loc[top_customer, "customer_name"]
n_orders = sales["order_id"].nunique()

CASES = [
    ("Which region generated the highest revenue?", [top_region]),
    ("Who is the top customer by revenue? Use customer names.", [top_customer_name]),
    ("How many distinct orders are there?", [f"{n_orders:,}", str(n_orders)]),
    ("Detect anomalies in the sales data.", ["quantity"]),
]


def main() -> int:
    headers = {"X-Session-Id": uuid.uuid4().hex}
    client = httpx.Client(base_url=BASE, headers=headers, timeout=180)
    files = [("files", (p.name, p.read_bytes(), "text/csv")) for p in sorted(DATA.glob("*.csv"))]
    client.post("/api/upload", files=files).raise_for_status()

    failures = 0
    for question, expected_any in CASES:
        r = client.post("/api/chat", json={"message": question})
        if r.status_code != 200:
            print(f"FAIL  {question}  (HTTP {r.status_code})")
            failures += 1
            continue
        answer = r.json()["answer"]
        ok = any(e.lower() in answer.lower() for e in expected_any)
        print(f"{'PASS' if ok else 'FAIL'}  {question}  expected one of {expected_any}")
        failures += 0 if ok else 1
    print(f"\n{len(CASES) - failures}/{len(CASES)} passed")
    return failures


if __name__ == "__main__":
    sys.exit(main())
