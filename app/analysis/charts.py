"""Turn an LLM chart spec plus a query result into a renderer-ready payload."""
from __future__ import annotations

import numpy as np
import pandas as pd

CHART_TYPES = {"bar", "line", "pie", "doughnut", "scatter", "area"}
_LIMITS = {"pie": 20, "doughnut": 20, "bar": 60, "line": 400, "area": 400, "scatter": 1500}


class ChartError(ValueError):
    pass


def _resolve(name: str, df: pd.DataFrame) -> str:
    if name in df.columns:
        return name
    lowered = {c.lower(): c for c in df.columns}
    if str(name).lower() in lowered:
        return lowered[str(name).lower()]
    raise ChartError(f"Column '{name}' is not in the result (available: {list(df.columns)}).")


def _label(value) -> str:
    if isinstance(value, pd.Timestamp):
        return value.date().isoformat() if value.time() == pd.Timestamp(0).time() else value.isoformat()
    return str(value)


def _num(series: pd.Series) -> list:
    nums = pd.to_numeric(series, errors="coerce")
    return [None if (v is None or np.isnan(v)) else round(float(v), 4) for v in nums]


def build_chart(spec: dict, df: pd.DataFrame) -> dict:
    ctype = str(spec.get("type", "")).lower()
    if ctype not in CHART_TYPES:
        raise ChartError(f"Unsupported chart type '{ctype}'. Use one of {sorted(CHART_TYPES)}.")
    if df is None or df.empty:
        raise ChartError("The query returned no rows to plot.")

    x = _resolve(spec.get("x"), df) if spec.get("x") else df.columns[0]
    y_raw = spec.get("y") or [c for c in df.columns if c != x][:1]
    if isinstance(y_raw, str):
        y_raw = [y_raw]
    if not y_raw:
        raise ChartError("No y column was provided.")
    ys = [_resolve(c, df) for c in y_raw]
    if ctype in {"pie", "doughnut"}:
        ys = ys[:1]

    data = df.head(_LIMITS[ctype])
    base = {"type": ctype, "title": spec.get("title") or "", "x_label": x, "y_label": ", ".join(ys)}

    if ctype == "scatter":
        xs, y0 = _num(data[x]), _num(data[ys[0]])
        points = [{"x": a, "y": b} for a, b in zip(xs, y0) if a is not None and b is not None]
        if not points:
            raise ChartError("Scatter charts need numeric x and y columns.")
        return {**base, "labels": [], "datasets": [{"label": f"{ys[0]} vs {x}", "data": points}]}

    datasets = []
    for col in ys:
        values = _num(data[col])
        if all(v is None for v in values):
            raise ChartError(f"Column '{col}' is not numeric, so it cannot be plotted.")
        datasets.append({"label": col, "data": values})
    return {**base, "labels": [_label(v) for v in data[x]], "datasets": datasets}
