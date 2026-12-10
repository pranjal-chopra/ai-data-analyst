"""Data quality checks."""
from __future__ import annotations

import re

import pandas as pd

_NON_NEGATIVE_HINT = re.compile(r"(quantity|qty|price|amount|cost|revenue|sales|count|age|units)")
_WEIGHT = {"high": 15, "medium": 7, "low": 2}


def _issue(kind: str, severity: str, message: str, column: str | None = None) -> dict:
    return {"type": kind, "severity": severity, "column": column, "message": message}


def quality_report(df: pd.DataFrame, table: str = "data") -> dict:
    n = len(df)
    issues: list[dict] = []

    dups = int(df.duplicated().sum())
    if dups:
        issues.append(_issue("duplicate_rows", "medium", f"{dups} fully duplicated rows ({dups / n:.1%})."))

    for col in df.columns:
        s = df[col]
        nulls = int(s.isna().sum())
        if nulls:
            pct = nulls / n
            sev = "high" if pct >= 0.3 else "medium" if pct >= 0.05 else "low"
            issues.append(_issue("missing_values", sev, f"{nulls} missing values ({pct:.1%}).", col))

        if n > 1 and s.nunique(dropna=True) <= 1:
            issues.append(_issue("constant_column", "low", "Column has a single value, so it carries no signal.", col))

        if pd.api.types.is_object_dtype(s) or pd.api.types.is_string_dtype(s):
            raw = s.dropna().astype(str)
            if not raw.empty and raw.str.strip().str.lower().nunique() < raw.nunique():
                issues.append(
                    _issue("inconsistent_text", "medium", "Values differ only by case or whitespace.", col)
                )

        if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
            if _NON_NEGATIVE_HINT.search(col):
                neg = int((s < 0).sum())
                if neg:
                    issues.append(
                        _issue("negative_values", "medium", f"{neg} negative values in a column that is usually non-negative.", col)
                    )

    score = max(0, 100 - sum(_WEIGHT[i["severity"]] for i in issues))
    return {"table": table, "rows": n, "columns": int(df.shape[1]), "score": score, "issues": issues}


def summarise(report: dict) -> str:
    if not report["issues"]:
        return f"table={report['table']}: no data quality issues found (score {report['score']}/100)."
    lines = [f"table={report['table']} score={report['score']}/100 rows={report['rows']}"]
    for i in report["issues"][:15]:
        col = f" [{i['column']}]" if i["column"] else ""
        lines.append(f"- ({i['severity']}){col} {i['message']}")
    return "\n".join(lines)
