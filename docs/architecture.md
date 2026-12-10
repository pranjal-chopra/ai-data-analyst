# Architecture

```mermaid
flowchart LR
    subgraph Browser
        UI["Web UI<br/>upload, chat, charts"]
    end

    subgraph API["FastAPI service"]
        R["Routes<br/>upload, chat, stream,<br/>anomalies, quality, report"]
        V["CSV validation<br/>encoding, delimiter,<br/>dates, names"]
        S["Session manager<br/>history + data per session"]
        A["Analyst agent<br/>plan, act, observe loop"]
        G["SQL guard<br/>read-only, single statement"]
        T1["DuckDB store<br/>cache + timeout"]
        T2["Anomaly detector<br/>IQR + modified z-score"]
        T3["Data quality checks"]
        C["Chart builder"]
    end

    LLM[("LLM provider<br/>Anthropic or OpenAI")]

    UI -- "CSV files" --> R --> V --> S
    UI -- "question (SSE)" --> R --> A
    A <-- "JSON actions and observations" --> LLM
    A --> G --> T1
    A --> T2
    A --> T3
    A --> C
    S -. "history" .-> A
    S -. "tables" .-> T1
    A -- "answer, SQL, pandas, chart,<br/>reasoning, trace" --> UI
```

## Request flow

1. The browser uploads CSVs. Each file is validated (extension, size, encoding, delimiter, empty or header-only files), column names are normalised, date columns are parsed, and the frame is registered as a DuckDB table in that session's in-memory database.
2. The user asks a question. The agent builds a system prompt containing the live schema (types, ranges, sample values) and the recent conversation turns.
3. The LLM replies with one JSON action per turn: `run_sql`, `detect_anomalies`, `data_quality` or `final`.
4. Tool actions execute server-side. SQL goes through the guard, then DuckDB (external file access disabled, row cap, timeout, LRU cache). The result comes back to the model as an observation. SQL errors are returned too, so the model can repair its own query.
5. On `final`, the server builds the chart from real query results (the model only chooses chart type and columns), attaches a data preview, the SQL, equivalent pandas code, the reasoning and the step trace, and stores a compact turn in the session history.

## Design decisions

| Decision | Why |
| --- | --- |
| Model writes SQL, server runs it | Numbers come from the data, not from the model's memory. The model cannot do arithmetic on rows it never saw. |
| Provider-agnostic JSON action protocol | Works the same on Anthropic and OpenAI, and is trivial to test with a scripted fake LLM. |
| DuckDB per session | Fast analytical SQL over pandas frames, no server to run, easy isolation between sessions. |
| Defence in depth for SQL | Regex guard, single `SELECT`/`WITH` statement, DuckDB `enable_external_access=false` with the configuration locked, row limit, query timeout. |
| Anomalies are computed, then explained | Detection is deterministic (IQR fences plus modified z-score, log scale for skewed columns). The LLM only explains. Every flag carries a reason string. |
| History stores final answers and SQL, not tool traces | Keeps context small while still resolving follow-ups like "now by month". |
