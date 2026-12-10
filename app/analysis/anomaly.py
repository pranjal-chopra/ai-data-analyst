"""Statistical anomaly detection with human-readable explanations."""
from __future__ import annotations

import numpy as np
import pandas as pd

MZ_THRESHOLD = 3.5  # Iglewicz and Hoaglin recommendation for the modified z-score
IQR_MULTIPLIER = 1.5
MIN_VALUES = 8
SKEW_LIMIT = 1.0  # beyond this the column is analysed on a signed-log scale


def _py(value):
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return None
    if isinstance(value, pd.Timestamp):
        return value.date().isoformat()
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        return None if np.isnan(value) else round(float(value), 4)
    if pd.isna(value):
        return None
    return value


def _is_id_like(name: str, s: pd.Series) -> bool:
    if name == "id" or name.endswith("_id"):
        return True
    return bool(pd.api.types.is_integer_dtype(s) and len(s) > 0 and s.nunique() / len(s) > 0.98)


def _symlog(x):
    return np.sign(x) * np.log1p(np.abs(x))


def _inv_symlog(x):
    return np.sign(x) * np.expm1(np.abs(x))


def numeric_columns(df: pd.DataFrame) -> list[str]:
    cols = []
    for c in df.columns:
        s = df[c]
        if pd.api.types.is_bool_dtype(s) or not pd.api.types.is_numeric_dtype(s):
            continue
        if _is_id_like(c, s):
            continue
        cols.append(c)
    return cols


def detect_anomalies(
    df: pd.DataFrame,
    table: str = "data",
    columns: list[str] | None = None,
    max_examples: int = 10,
) -> dict:
    """Flag values that are extreme under both the IQR fences and the modified z-score."""
    candidates = [c for c in (columns or numeric_columns(df)) if c in df.columns]
    findings: list[dict] = []
    skipped: list[str] = []
    total = 0

    for col in candidates:
        s = pd.to_numeric(df[col], errors="coerce")
        valid = s.dropna()
        if len(valid) < MIN_VALUES:
            skipped.append(col)
            continue

        skewed = abs(float(valid.skew())) > SKEW_LIMIT
        t = _symlog(s) if skewed else s  # t = values on the scale used for detection
        tv = t.dropna()

        q1, q3 = tv.quantile([0.25, 0.75])
        iqr = q3 - q1
        t_lower, t_upper = q1 - IQR_MULTIPLIER * iqr, q3 + IQR_MULTIPLIER * iqr
        lower = float(_inv_symlog(t_lower)) if skewed else float(t_lower)
        upper = float(_inv_symlog(t_upper)) if skewed else float(t_upper)
        median = valid.median()
        t_median = tv.median()
        mad = (tv - t_median).abs().median()
        if mad > 0:
            score = 0.6745 * (t - t_median) / mad
            score_name = "modified z-score"
        else:
            std = tv.std()
            if not std or np.isnan(std):
                continue
            score = (t - tv.mean()) / std
            score_name = "z-score"

        flagged = s[((t < t_lower) | (t > t_upper)) & (score.abs() > MZ_THRESHOLD)].index
        if len(flagged) == 0:
            continue

        order = score.loc[flagged].abs().sort_values(ascending=False).index[:max_examples]
        other_cols = [c for c in df.columns if c != col][:6]
        scale_note = ", measured on a log scale because the column is right-skewed" if skewed else ""
        examples = []
        for idx in order:
            value = float(s.loc[idx])
            direction = "high" if t.loc[idx] > t_upper else "low"
            if direction == "high":
                detail = f"above the upper fence of {upper:,.2f} (Q3 + 1.5 x IQR{scale_note})"
            else:
                detail = f"below the lower fence of {lower:,.2f} (Q1 - 1.5 x IQR{scale_note})"
            examples.append(
                {
                    "row": int(df.index.get_loc(idx)) + 1,
                    "value": _py(value),
                    "score": round(float(score.loc[idx]), 2),
                    "direction": direction,
                    "reason": (
                        f"{col} = {value:,.2f} is {detail}; {score_name} "
                        f"{float(score.loc[idx]):.1f} exceeds {MZ_THRESHOLD}. Typical value (median) is {median:,.2f}."
                    ),
                    "context": {c: _py(df.loc[idx, c]) for c in other_cols},
                }
            )

        total += len(flagged)
        findings.append(
            {
                "column": col,
                "flagged": int(len(flagged)),
                "lower_bound": round(float(lower), 4),
                "upper_bound": round(float(upper), 4),
                "median": round(float(median), 4),
                "scale": "log" if skewed else "linear",
                "examples": examples,
            }
        )

    findings.sort(key=lambda f: f["flagged"], reverse=True)
    return {
        "table": table,
        "method": f"IQR fences (1.5x) combined with modified z-score > {MZ_THRESHOLD}",
        "columns_checked": candidates,
        "columns_skipped": skipped,
        "total_flagged": total,
        "findings": findings,
    }


def summarise(report: dict, max_findings: int = 5) -> str:
    """Compact text for feeding back to the LLM."""
    if not report["findings"]:
        return f"table={report['table']}: no anomalies found in {report['columns_checked']}."
    lines = [f"table={report['table']} method={report['method']} total_flagged={report['total_flagged']}"]
    for f in report["findings"][:max_findings]:
        lines.append(
            f"- column {f['column']}: {f['flagged']} flagged, normal range "
            f"[{f['lower_bound']}, {f['upper_bound']}], median {f['median']}"
        )
        for ex in f["examples"][:3]:
            lines.append(f"    row {ex['row']}: value {ex['value']} ({ex['reason']}) context={ex['context']}")
    return "\n".join(lines)
