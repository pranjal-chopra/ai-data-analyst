# AI Data Analyst

Upload one or more CSV files and ask questions in plain English. The app answers with numbers computed from your data, shows the SQL and pandas code behind each answer, draws charts, flags anomalies with explanations, and remembers the conversation.

Built for the Digital Back Office AI Engineer assignment.

> **Demo:** add your demo video link here (10 to 30 seconds).
> **Screenshots:** add images to `docs/screenshots/` and link them here.
>
> ```md
> ![Chat with chart](docs/screenshots/chat.png)
> ![Anomaly detection](docs/screenshots/anomalies.png)
> ```

## Features

| Requirement | How it is covered |
| --- | --- |
| Upload and validate multiple CSVs | Drag and drop, up to 10 files. Checks extension, size, emptiness, encoding (UTF-8 with Latin-1 fallback), delimiter sniffing, header-only files, duplicate or odd column names, date parsing. Bad files are rejected with a reason while good files still load. |
| Natural language questions | LLM agent plans and runs DuckDB SQL, then explains the result. Joins across files work (for example sales to customers). |
| Insights and summaries | Final answers lead with the finding and back it with figures from query results. |
| Charts | Bar, line, area, pie, doughnut and scatter, rendered with Chart.js from real query results. |
| SQL and pandas code | Every analysis returns the SQL, plus equivalent pandas code, each with a copy button. |
| Anomaly detection with reasons | IQR fences combined with modified z-score. Skewed columns are analysed on a log scale. Each flagged value includes a plain-language reason and row context. |
| Explanations | Every answer has a Reasoning tab (tables, columns, assumptions) and a Steps tab (the tool calls the agent made). |
| Conversation context | Last 8 turns are sent with each question, so "now by month" and "what about those customers?" work. |

Bonus items included: multi-file analysis, data quality checks, agentic tool loop with self-repair on SQL errors, query caching, optional API key authentication, report export (Markdown), progress streaming (SSE), request logging, automated tests and a small evaluation script.

## Quick start

### Docker (recommended)

```bash
cp .env.example .env          # add ANTHROPIC_API_KEY (or OPENAI_API_KEY and LLM_PROVIDER=openai)
docker compose up --build
```

Open http://localhost:8000 and drop in the files from `sample_data/`.

### Local

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env                                   # add your API key
uvicorn app.main:app --reload
```

Python 3.11 or newer.

## Try it

Load `sample_data/sales.csv` and `sample_data/customers.csv`, then ask:

- Which region generated the highest revenue?
- Show monthly sales trends.
- Which products are underperforming?
- What are the top five customers? (joins both files)
- Generate SQL for this analysis.
- Detect anomalies in the dataset.
- Now break that down by category. (follow-up using context)

The sample data contains deliberate problems: four bulk-order outliers, three negative revenue refunds, six duplicate rows and 25 missing regions. Regenerate it with `python scripts/generate_sample_data.py`.

## Configuration

| Variable | Default | Notes |
| --- | --- | --- |
| `LLM_PROVIDER` | `anthropic` | `anthropic` or `openai` |
| `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` | empty | The app boots without a key and returns a clear error on the first question. |
| `LLM_MODEL` | provider default | `claude-sonnet-5-5` or `gpt-4o` |
| `APP_API_KEY` | empty | If set, every `/api` call needs an `X-API-Key` header. The UI prompts for it. |
| `MAX_UPLOAD_MB` | 25 | Per file |
| `LOG_LEVEL` | `INFO` | |

More limits (row cap, session TTL, agent steps, query timeout) live in `app/config.py` and can be set as environment variables.

## Architecture

```mermaid
flowchart LR
    UI["Web UI<br/>upload, chat, charts"] -- CSV files --> R["FastAPI routes"]
    R --> V["CSV validation"] --> S["Session<br/>history + DuckDB tables"]
    UI -- "question (SSE)" --> R --> A["Analyst agent<br/>plan, act, observe"]
    A <-- "JSON actions" --> LLM[("Anthropic / OpenAI")]
    A --> G["SQL guard"] --> D["DuckDB<br/>cache, timeout, row cap"]
    A --> AN["Anomaly detector"]
    A --> Q["Data quality checks"]
    A --> C["Chart builder"]
    S -.-> A
    S -.-> D
    A -- "answer, SQL, pandas,<br/>chart, reasoning, trace" --> UI
```

See [docs/architecture.md](docs/architecture.md) for the request flow and design decisions.

### Project layout

```
app/
  main.py            FastAPI app, routes, SSE streaming, auth, logging
  agent.py           Plan/act/observe loop, tool execution, final answer assembly
  prompts.py         System prompt and JSON action protocol
  session.py         Per-session data store and conversation history
  config.py          Settings from environment
  llm/               Provider adapters (Anthropic, OpenAI)
  data/              CSV validation, DuckDB store, schema profiling
  analysis/          SQL guard, anomaly detection, quality checks, chart builder
  static/index.html  Single-page UI
tests/               44 tests (unit, agent with a scripted LLM, API)
scripts/             Sample data generator, evaluation script
sample_data/         sales.csv, customers.csv
```

## API

All `/api` routes need an `X-Session-Id` header (the UI generates one per tab).

| Method and path | Purpose |
| --- | --- |
| `POST /api/upload` | Multipart `files`. Returns loaded datasets and per-file errors. |
| `GET /api/datasets` | List loaded tables with column profiles. |
| `DELETE /api/datasets/{table}` | Remove a table. |
| `POST /api/chat` | `{"message": "..."}`. Returns answer, reasoning, sql, pandas, chart, table, anomalies, trace. |
| `POST /api/chat/stream` | Same request. Server-sent events: `step` per tool call, then `final`. |
| `POST /api/anomalies` | Run anomaly detection directly, optionally for one table. |
| `GET /api/quality` | Data quality report for all tables. |
| `GET /api/report` | Conversation as a Markdown report. |
| `POST /api/reset` | Clear the session. |
| `GET /health` | Liveness check. |

## Testing

```bash
pytest                          # 44 tests, no API key needed
python scripts/eval.py          # needs the server running and a real API key
```

The agent tests use a scripted fake LLM, so they check the loop itself: SQL repair after errors, blocked unsafe SQL, invalid JSON retries, history passing, the step limit, charts built from real results.

`scripts/eval.py` asks a live server questions whose answers are computed with pandas (top region, top customer, order count, anomalies) and reports pass or fail.

## Safety and error handling

- SQL is read-only: one `SELECT` or `WITH` statement, no file or system functions. DuckDB also runs with external access disabled and its configuration locked. Results are capped at 5,000 rows and queries time out after 20 seconds.
- Data values and tool output are treated as untrusted in the prompt, which reduces prompt injection from CSV contents.
- Upload failures return a reason per file. LLM failures return a 502 with a readable message. A model that returns invalid JSON gets told and retried. A model that cannot finish within its step budget returns a clear message instead of hanging.
- Sessions are in memory and expire after 120 minutes.

## Assumptions and limitations

- Sessions live in memory in a single process. For multiple workers, move sessions to Redis and the data to per-user storage.
- Pandas code is shown for the user to copy. Only the SQL is executed.
- Anomaly detection is univariate, per numeric column. ID-like columns are skipped. It does not yet detect time series or multivariate anomalies.
- "Streaming" sends progress events for each tool call. The final answer arrives as one message, because the agent must finish its JSON reply before the server can validate and chart it.
- Revenue is computed as `quantity * unit_price` only when the data has no revenue column.
- Column names are normalised to snake_case on upload.
- Authentication is a single shared API key, which is enough to protect a demo deployment but is not user management.

## Ideas for next steps

Forecasting with a seasonal baseline, time-series anomaly detection, semantic search over text columns, persistent sessions, per-user auth, and a larger evaluation set with LLM-graded explanations.
