"""CSV validation and loading."""
from __future__ import annotations

import csv
import io
import re
import warnings
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd


class CSVValidationError(ValueError):
    """Raised when an uploaded file cannot be used."""


@dataclass
class LoadedCSV:
    frame: pd.DataFrame
    warnings: list[str] = field(default_factory=list)


_DATE_LIKE = re.compile(r"^\s*\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}")
_RESERVED = {
    "select", "from", "where", "order", "group", "table", "user", "index",
    "limit", "union", "join", "having", "case", "end", "all", "default",
}


def _slug(value: str) -> str:
    return re.sub(r"[^0-9a-zA-Z]+", "_", str(value).strip()).strip("_").lower()


def clean_column_names(columns) -> list[str]:
    """Lower snake_case, unique, never empty, never starting with a digit."""
    seen: dict[str, int] = {}
    out: list[str] = []
    for i, col in enumerate(columns):
        name = _slug(col) or f"col_{i + 1}"
        if name[0].isdigit():
            name = f"c_{name}"
        count = seen.get(name, 0)
        seen[name] = count + 1
        out.append(name if count == 0 else f"{name}_{count + 1}")
    return out


def sanitize_table_name(filename: str, taken: set[str]) -> str:
    name = _slug(Path(filename).stem) or "data"
    if name[0].isdigit():
        name = f"t_{name}"
    if name in _RESERVED:
        name = f"{name}_data"
    candidate, n = name, 2
    while candidate in taken:
        candidate = f"{name}_{n}"
        n += 1
    return candidate


def _decode(content: bytes) -> tuple[str, list[str]]:
    try:
        return content.decode("utf-8-sig"), []
    except UnicodeDecodeError:
        return content.decode("latin-1"), ["File is not UTF-8; decoded as Latin-1."]


def _sniff_delimiter(text: str) -> str:
    try:
        return csv.Sniffer().sniff(text[:5000], delimiters=",;\t|").delimiter
    except csv.Error:
        return ","


def _parse_dates(df: pd.DataFrame, notes: list[str]) -> None:
    for col in df.columns:
        s = df[col]
        if not (pd.api.types.is_object_dtype(s) or pd.api.types.is_string_dtype(s)):
            continue
        non_null = s.dropna().astype(str)
        if non_null.empty:
            continue
        looks_like_date = non_null.head(50).map(lambda v: bool(_DATE_LIKE.match(v))).mean() >= 0.9
        name_hint = any(h in col for h in ("date", "time", "_at"))
        if not (looks_like_date or name_hint):
            continue
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            parsed = pd.to_datetime(s, errors="coerce")
        if parsed.notna().sum() / len(non_null) >= 0.9:
            df[col] = parsed
            notes.append(f"Column '{col}' was parsed as dates.")


def validate_csv(filename: str, content: bytes, max_bytes: int, max_rows: int) -> LoadedCSV:
    """Validate raw upload bytes and return a cleaned DataFrame."""
    if not filename.lower().endswith(".csv"):
        raise CSVValidationError(f"{filename}: only .csv files are supported.")
    if not content.strip():
        raise CSVValidationError(f"{filename}: the file is empty.")
    if len(content) > max_bytes:
        raise CSVValidationError(f"{filename}: file is larger than {max_bytes // (1024 * 1024)} MB.")

    text, notes = _decode(content)
    sep = _sniff_delimiter(text)
    try:
        df = pd.read_csv(io.StringIO(text), sep=sep, low_memory=False)
    except pd.errors.EmptyDataError:
        raise CSVValidationError(f"{filename}: no columns found.") from None
    except (pd.errors.ParserError, ValueError) as exc:
        raise CSVValidationError(f"{filename}: could not parse CSV ({exc}).") from None

    # Drop columns that are entirely empty and unnamed (trailing delimiters).
    empty_unnamed = [c for c in df.columns if str(c).startswith("Unnamed:") and df[c].isna().all()]
    if empty_unnamed:
        df = df.drop(columns=empty_unnamed)
    if df.shape[1] == 0:
        raise CSVValidationError(f"{filename}: no usable columns found.")
    if len(df) == 0:
        raise CSVValidationError(f"{filename}: the file has a header but no rows.")
    if len(df) > max_rows:
        raise CSVValidationError(f"{filename}: more than {max_rows:,} rows.")

    old = [str(c) for c in df.columns]
    df.columns = clean_column_names(df.columns)
    if old != list(df.columns):
        notes.append("Column names were normalised to snake_case.")
    if sep != ",":
        notes.append(f"Detected delimiter {sep!r}.")

    _parse_dates(df, notes)
    return LoadedCSV(frame=df, warnings=notes)
