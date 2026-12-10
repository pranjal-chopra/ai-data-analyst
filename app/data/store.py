"""Per-session data store: DuckDB connection, schema profile, query cache."""
from __future__ import annotations

import json
import threading
import uuid
from collections import OrderedDict
from dataclasses import asdict, dataclass, field

import duckdb
import pandas as pd

from app.analysis.sql_guard import validate_select
from app.config import Settings
from app.data.validation import LoadedCSV, sanitize_table_name


class SQLExecutionError(RuntimeError):
    pass


@dataclass
class ColumnInfo:
    name: str
    dtype: str
    nulls: int
    unique: int
    samples: list[str] = field(default_factory=list)
    min: str | None = None
    max: str | None = None


@dataclass
class Dataset:
    id: str
    filename: str
    table: str
    rows: int
    columns: list[ColumnInfo]
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def _logical_type(s: pd.Series) -> str:
    if pd.api.types.is_bool_dtype(s):
        return "boolean"
    if pd.api.types.is_integer_dtype(s):
        return "integer"
    if pd.api.types.is_float_dtype(s):
        return "float"
    if pd.api.types.is_datetime64_any_dtype(s):
        return "datetime"
    return "text"


def _profile_column(df: pd.DataFrame, name: str) -> ColumnInfo:
    s = df[name]
    dtype = _logical_type(s)
    info = ColumnInfo(name=name, dtype=dtype, nulls=int(s.isna().sum()), unique=int(s.nunique(dropna=True)))
    if dtype in {"integer", "float"} and s.notna().any():
        info.min, info.max = f"{s.min():g}", f"{s.max():g}"
    elif dtype == "datetime" and s.notna().any():
        info.min, info.max = str(s.min().date()), str(s.max().date())
    elif dtype == "text":
        top = s.dropna().astype(str).value_counts().head(8).index
        info.samples = [v[:40] for v in top]
    return info


class DataStore:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._conn = duckdb.connect(":memory:")
        # Defence in depth: the SQL guard blocks file access, and DuckDB refuses it too.
        self._conn.execute("SET enable_external_access=false")
        self._conn.execute("SET lock_configuration=true")
        self._lock = threading.RLock()
        self._frames: dict[str, pd.DataFrame] = {}
        self._datasets: dict[str, Dataset] = {}  # keyed by table name
        self._cache: OrderedDict[str, pd.DataFrame] = OrderedDict()
        self.cache_hits = 0
        self.cache_misses = 0

    # ---- datasets ----
    @property
    def datasets(self) -> list[Dataset]:
        return list(self._datasets.values())

    def tables(self) -> list[str]:
        return list(self._datasets)

    def frame(self, table: str) -> pd.DataFrame:
        if table not in self._frames:
            raise KeyError(f"Unknown table '{table}'. Available: {self.tables()}")
        return self._frames[table]

    def add(self, filename: str, loaded: LoadedCSV) -> Dataset:
        with self._lock:
            for ds in list(self._datasets.values()):
                if ds.filename == filename:  # re-upload replaces the old version
                    self._remove_locked(ds.table)
            table = sanitize_table_name(filename, set(self._frames))
            df = loaded.frame
            self._conn.register(table, df)
            self._frames[table] = df
            dataset = Dataset(
                id=uuid.uuid4().hex[:12],
                filename=filename,
                table=table,
                rows=len(df),
                columns=[_profile_column(df, c) for c in df.columns],
                warnings=list(loaded.warnings),
            )
            self._datasets[table] = dataset
            self._cache.clear()
            return dataset

    def remove(self, table: str) -> bool:
        with self._lock:
            return self._remove_locked(table)

    def _remove_locked(self, table: str) -> bool:
        if table not in self._datasets:
            return False
        self._conn.unregister(table)
        self._frames.pop(table, None)
        self._datasets.pop(table, None)
        self._cache.clear()
        return True

    def clear(self) -> None:
        with self._lock:
            for t in self.tables():
                self._remove_locked(t)

    def schema_text(self) -> str:
        blocks = []
        for ds in self._datasets.values():
            lines = [f"TABLE {ds.table} ({ds.rows:,} rows, from {ds.filename})"]
            for c in ds.columns:
                extra = []
                if c.min is not None:
                    extra.append(f"range {c.min} to {c.max}")
                if c.samples:
                    shown = ", ".join(c.samples if c.unique <= 12 else c.samples[:4])
                    extra.append(f"{'values' if c.unique <= 12 else 'e.g.'}: {shown}")
                extra.append(f"{c.unique} unique")
                if c.nulls:
                    extra.append(f"{c.nulls} nulls")
                lines.append(f"  - {c.name} {c.dtype} ({'; '.join(extra)})")
            blocks.append("\n".join(lines))
        return "\n\n".join(blocks)

    # ---- queries ----
    def run_sql(self, sql: str) -> pd.DataFrame:
        clean = validate_select(sql)
        with self._lock:
            if clean in self._cache:
                self._cache.move_to_end(clean)
                self.cache_hits += 1
                return self._cache[clean].copy()
            self.cache_misses += 1
            timer = threading.Timer(self.settings.query_timeout_s, self._conn.interrupt)
            timer.start()
            try:
                df = self._conn.execute(
                    f"SELECT * FROM ({clean}) AS _q LIMIT {int(self.settings.result_row_limit)}"
                ).df()
            except duckdb.InterruptException:
                raise SQLExecutionError(f"Query timed out after {self.settings.query_timeout_s}s.") from None
            except duckdb.Error as exc:
                raise SQLExecutionError(str(exc)) from None
            finally:
                timer.cancel()
            self._cache[clean] = df
            while len(self._cache) > self.settings.cache_size:
                self._cache.popitem(last=False)
            return df.copy()


def frame_preview(df: pd.DataFrame, limit: int) -> dict:
    """JSON-safe preview of a result frame."""
    head = df.head(limit)
    payload = json.loads(head.to_json(orient="split", date_format="iso", index=False))
    return {"columns": payload["columns"], "rows": payload["data"], "total_rows": int(len(df))}
