"""Read-only SQL guard. Defence in depth: DuckDB also runs with external access disabled."""
from __future__ import annotations

import re


class SQLGuardError(ValueError):
    pass


_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|create|attach|detach|copy|export|import|install|"
    r"load|pragma|call|truncate|vacuum|checkpoint)\b",
    re.IGNORECASE,
)
_FILE_FUNCS = re.compile(
    r"\b(read_\w+|glob|parquet_scan|csv_scan|json_scan|sniff_csv|duckdb_\w+|"
    r"query_table|query)\s*\(",
    re.IGNORECASE,
)
_LINE_COMMENT = re.compile(r"--[^\n]*")
_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
_STRING = re.compile(r"'(?:[^']|'')*'")
_QUOTED_IDENT = re.compile(r'"(?:[^"]|"")*"')


def validate_select(sql: str) -> str:
    """Return a cleaned, single read-only statement or raise SQLGuardError."""
    if not isinstance(sql, str) or not sql.strip():
        raise SQLGuardError("SQL is empty.")

    cleaned = _BLOCK_COMMENT.sub(" ", sql)
    cleaned = _LINE_COMMENT.sub(" ", cleaned).strip().rstrip(";").strip()
    if not cleaned:
        raise SQLGuardError("SQL is empty.")

    # Inspect with literals and quoted identifiers removed so values cannot trigger rules.
    probe = _QUOTED_IDENT.sub('""', _STRING.sub("''", cleaned))
    if ";" in probe:
        raise SQLGuardError("Only a single statement is allowed.")
    if not re.match(r"^\s*(select|with|\()", probe, re.IGNORECASE):
        raise SQLGuardError("Only SELECT queries are allowed.")
    if _FORBIDDEN.search(probe):
        raise SQLGuardError("Query contains a keyword that is not allowed (read-only mode).")
    if _FILE_FUNCS.search(probe):
        raise SQLGuardError("File and system functions are not allowed.")
    return cleaned
