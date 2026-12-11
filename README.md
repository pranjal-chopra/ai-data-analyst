# AI Data Analyst

Upload one or more CSV files and ask questions in plain English. The app answers with numbers computed from your data, shows the SQL and pandas code behind each answer, draws charts, flags anomalies with explanations, and remembers the conversation.

Built for the Digital Back Office AI Engineer assignment.

**Quick links:** [Architecture diagram](#architecture) | [Screenshots](#screenshots) | [Quick start](#quick-start) | [Bonus features](#bonus-features) | [Assumptions](#assumptions-and-limitations)

**Demo video:** [Demo video](https://drive.google.com/file/d/1a6zr8TvyIir-B1ZmtbIohv_VZdUVnu0w/view?usp=sharing)

## Screenshots

| | |
| --- | --- |
| ![Interface](docs/screenshots/01-interface.png) | ![Anomaly detection](docs/screenshots/02-anomalies.png) |
| Upload, schema profile and example questions | Anomalies flagged with reasons |
| ![General query](docs/screenshots/03-general-query.png) | ![Pie chart](docs/screenshots/04-pie-chart.png) |
| Natural language question answered from the data | Pie chart built from real query results |
| ![Second general query](docs/screenshots/05-general-query-2.png) | ![Multi-series chart](docs/screenshots/06-multi-series.png) |
| Table answer with the key findings | Multi-series bar chart |

![Generated SQL and pandas code](docs/screenshots/07-generate-code.png)

Generated SQL and pandas code with copy buttons.

## Features

| Requirement | How it is covered |
| --- | --- |
| Upload and validate multiple CSVs | Drag and drop, up to 10 files. Checks extension, size, emptiness, encoding (UTF-8 with Latin-1 fallback), delimiter, header-only files, duplicate or odd column names, and date parsing. Bad files are rejected with a reason while good files still load. |
| Natural language questions | An LLM agent plans and runs DuckDB SQL, then explains the result. Joins across files work (for example sales to customers). |
| Insights and summaries | Answers lead with the finding and back it with figures from query results. |
| Charts | Bar, line, area, pie, doughnut and scatter, rendered with Chart.js from real query results. |
| SQL and pandas code | Every analysis returns the SQL and equivalent pandas code, each with a copy button. |
| Anomaly detection with reasons | IQR fences combined with a modified z-score. Skewed columns are analysed on a log scale. Each flagged value has a plain-language reason and row context. |
| Explanations | Each answer has a Reasoning tab (tables, columns, assumptions) and a Steps tab (the tool calls the agent made). |
| Conversation context | The last 8 turns are sent with each question, so "now by month" and "only for 2025" work. |

## Bonus features

| Bonus item | Status | Where |
| --- | --- | --- |
| Multi-file analysis | Done | Joins across uploaded files |
| Data quality checks | Done | Duplicates, missing values, inconsistent text, negative values, quality score |
| Agentic workflows | Done | `app/agent.py`: plan, act, observe loop with SQL self-repair and a step limit |
| Tool calling | Partial | Tools (SQL, anomalies, quality) are called through a JSON action protocol, not the provider's native function-calling API, so it works with any model |
| Caching | Done | LRU cache of SQL results per session, cleared when data changes |
| Authentication | Done | Optional shared API key via `APP_API_KEY` |
| Export reports | Done | Conversation downloads as a Markdown report |
| Streaming responses | Partial | Progress events stream per tool call. The final answer arrives as one message |
| Observability and logging | Done (basic) | Request IDs, timings, agent step logs, an `/health` endpoint |
| Evaluation framework | Done (small) | `scripts/eval.py` plus 46 automated tests |
| Dashboard generation | Not done | |
| Forecasting | Not done | |
| Semantic search | Not done | |

## Model used

The app is tested with **Groq's free tier running `openai/gpt-oss-120b`**.

The code reads `LLM_PROVIDER=openai`, which means "any OpenAI-compatible API", not the OpenAI company. Groq, Gemini and Ollama all accept this format, so one client covers them. Set `OPENAI_BASE_URL` and `LLM_MODEL` to switch. Anthropic is also supported with `LLM_PROVIDER=anthropic`.

## Quick start

### Docker (recommended)

```bash
cp .env.example .env     # Windows: copy .env.example .env
# edit .env and add your API key
docker compose up --build
```

Open http://localhost:8000 and upload the files from `sample_data/`.

### Local

```bash
pip install -r requirements-dev.txt
cp .env.example .env     # Windows: copy .env.example .env
python -m uvicorn app.main:app --reload
```

Python 3.11 or newer. A virtual environment is optional but recommended.

### Configuration

Create a free key at https://console.groq.com and put this in `.env`:

```dotenv
LLM_PROVIDER=openai
OPENAI_API_KEY=your-groq-key
OPENAI_BASE_URL=https://api.groq.com/openai/v1
LLM_MODEL=openai/gpt-oss-120b
```

| Variable | Default | Notes |
| --- | --- | --- |
| `LLM_PROVIDER` | `anthropic` | `openai` (any OpenAI-compatible API) or `anthropic` |
| `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` | empty | The app boots without a key and shows a clear error on the first question |
| `OPENAI_BASE_URL` | empty | Provider endpoint, for example Groq, Gemini or Ollama |
| `LLM_MODEL` | provider default | Model id |
| `APP_API_KEY` | empty | If set, every `/api` call needs an `X-API-Key` header. The UI prompts for it |
| `MAX_UPLOAD_MB` | 25 | Per file |
| `LOG_LEVEL` | `INFO` | |

Restart the server after changing `.env`. Further limits (row cap, session TTL, agent steps, query timeout) are in `app/config.py` and can be set as environment variables.

Free tiers have rate limits. If you see a 429 or 503 error, wait a minute and ask again.

## Try it

Load `sample_data/sales.csv` and `sample_data/customers.csv`, then ask:

- Which region generated the highest revenue?
- Show monthly sales trends.
- Which products are underperforming?
- What are the top five customers? (joins both files)
- Generate SQL for this analysis.
- Detect anomalies in the dataset.
- Now break that down by category. (follow-up using context)

The sample data has deliberate problems for the checks to find: four bulk-order outliers, three negative revenue refunds, six duplicate rows and 25 missing regions. Regenerate it with `python scripts/generate_sample_data.py`.

## Architecture

```mermaid
flowchart LR
    UI["Web UI<br/>upload, chat, charts"] -- CSV files --> R["FastAPI routes"]
    R --> V["CSV validation"] --> S["Session<br/>history + DuckDB tables"]
    UI -- "question (SSE)" --> R --> A["Analyst agent<br/>plan, act, observe"]
    A <-- "JSON actions" --> LLM[("LLM provider<br/>Groq / Anthropic / other")]
    A --> G["SQL guard"] --> D["DuckDB<br/>cache, timeout, row cap"]
    A --> AN["Anomaly detector"]
    A --> Q["Data quality checks"]
    A --> C["Chart builder"]
    S -.-> A
    S -.-> D
    A -- "answer, SQL, pandas,<br/>chart, reasoning, trace" --> UI
```

A longer write-up with the request flow and design decisions is in [docs/architecture.md](docs/architecture.md).

How a question is answered:

1. The agent sends the live schema, recent conversation and the question to the model.
2. The model replies with one JSON action: `run_sql`, `detect_anomalies`, `data_quality` or `final`.
3. The server runs the tool and returns the result as an observation. SQL errors go back to the model so it can fix its own query.
4. The server refuses a final answer until at least one tool has run, so figures always come from the data, never from the model's memory.
5. On `final`, the server builds the chart from real query results and returns the answer with SQL, pandas code, reasoning and the step trace.

### Project layout

```
app/
  main.py            FastAPI app, routes, SSE streaming, auth, logging
  agent.py           Plan/act/observe loop, tool execution, answer assembly
  prompts.py         System prompt and JSON action protocol
  session.py         Per-session data store and conversation history
  config.py          Settings from environment
  llm/               Provider adapters (OpenAI-compatible, Anthropic)
  data/              CSV validation, DuckDB store, schema profiling
  analysis/          SQL guard, anomaly detection, quality checks, chart builder
  static/index.html  Single-page UI
tests/               46 tests (unit, agent with a scripted LLM, API)
scripts/             Sample data generator, evaluation script
sample_data/         sales.csv, customers.csv
docs/                Architecture notes and screenshots
```

## API

All `/api` routes need an `X-Session-Id` header (the UI generates one per tab).

| Method and path | Purpose |
| --- | --- |
| `POST /api/upload` | Multipart `files`. Returns loaded datasets and per-file errors |
| `GET /api/datasets` | List loaded tables with column profiles |
| `DELETE /api/datasets/{table}` | Remove a table |
| `POST /api/chat` | `{"message": "..."}`. Returns answer, reasoning, sql, pandas, chart, table, anomalies, trace |
| `POST /api/chat/stream` | Same request. Server-sent events: `step` per tool call, then `final` |
| `POST /api/anomalies` | Run anomaly detection directly, optionally for one table |
| `GET /api/quality` | Data quality report for all tables |
| `GET /api/report` | Conversation as a Markdown report |
| `POST /api/reset` | Clear the session |
| `GET /health` | Liveness check |

## Testing

```bash
python -m pytest             # 46 tests, no API key needed
python scripts/eval.py       # needs the server running and a real API key
```

The agent tests use a scripted fake LLM, so they check the loop itself: SQL repair after errors, blocked unsafe SQL, invalid JSON retries, history passing, the step limit, rejecting answers that skip the data, and charts built from real results.

`scripts/eval.py` asks a live server questions whose answers are computed with pandas (top region, top customer, order count, anomalies) and reports pass or fail.

## Safety and error handling

- SQL is read-only: one `SELECT` or `WITH` statement, no file or system functions. DuckDB also runs with external access disabled and its configuration locked. Results are capped at 5,000 rows and queries time out after 20 seconds.
- Data values and tool output are treated as untrusted in the prompt, which reduces prompt injection from CSV contents.
- Upload failures return a reason per file. LLM failures return a readable error. Invalid JSON from the model is rejected and retried. A model that cannot finish within its step budget returns a clear message.
- Sessions are in memory and expire after 120 minutes.

## Assumptions and limitations

- Sessions live in memory in one process. For several workers, move sessions to Redis and the data to per-user storage.
- Pandas code is shown for the user to copy. Only the SQL is executed.
- Anomaly detection is per numeric column. ID-like columns are skipped. Time-series and multivariate anomalies are not detected.
- Streaming sends progress events for each tool call. The final answer arrives as one message, because the server must validate the model's JSON before it can build the chart.
- Revenue is computed as `quantity * unit_price` only when the data has no revenue column.
- Column names are normalised to snake_case on upload.
- Authentication is a single shared API key, which protects a demo deployment but is not user management.
- Answer quality depends on the model. The numbers always come from executed SQL, so check the Data and SQL tabs when a result looks off.

## Next steps

Forecasting with a seasonal baseline, time-series anomaly detection, dashboards, semantic search over text columns, persistent sessions, per-user auth, and a larger evaluation set.
