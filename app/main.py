"""FastAPI application: REST endpoints, SSE streaming, static UI."""
from __future__ import annotations

import json
import logging
import queue
import re
import secrets
import threading
import time
import uuid
from pathlib import Path

from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from app.agent import AnalystAgent, NoDataError
from app.analysis import anomaly as anomaly_mod
from app.analysis import quality as quality_mod
from app.config import Settings, get_settings
from app.data.validation import CSVValidationError, validate_csv
from app.llm.base import LLMClient, LLMError
from app.llm.providers import build_llm
from app.schemas import AnomalyRequest, ChatRequest, ChatResponse
from app.session import Session, SessionManager

log = logging.getLogger("api")
STATIC_DIR = Path(__file__).parent / "static"
_SESSION_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def create_app(settings: Settings | None = None, llm: LLMClient | None = None) -> FastAPI:
    settings = settings or get_settings()
    logging.basicConfig(
        level=settings.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    app = FastAPI(title="AI Data Analyst", version="1.0.0")
    sessions = SessionManager(settings)
    llm_holder: dict[str, LLMClient | None] = {"client": llm}

    def get_agent() -> AnalystAgent:
        if llm_holder["client"] is None:
            llm_holder["client"] = build_llm(settings)  # lazy so the app boots without a key
        return AnalystAgent(llm_holder["client"], settings)

    # ---- dependencies ----
    def require_auth(x_api_key: str | None = Header(default=None)) -> None:
        if settings.app_api_key and not secrets.compare_digest(x_api_key or "", settings.app_api_key):
            raise HTTPException(status_code=401, detail="Invalid or missing API key.")

    def get_session(x_session_id: str | None = Header(default=None)) -> Session:
        if not x_session_id or not _SESSION_ID.match(x_session_id):
            raise HTTPException(status_code=400, detail="Missing or invalid X-Session-Id header.")
        return sessions.get(x_session_id)

    auth = [Depends(require_auth)]

    # ---- middleware and error handlers ----
    @app.middleware("http")
    async def request_logging(request: Request, call_next):
        rid = uuid.uuid4().hex[:8]
        start = time.perf_counter()
        response = await call_next(request)
        ms = (time.perf_counter() - start) * 1000
        if request.url.path.startswith("/api"):
            log.info("rid=%s %s %s -> %s %.0fms", rid, request.method, request.url.path, response.status_code, ms)
        response.headers["X-Request-ID"] = rid
        return response

    @app.exception_handler(LLMError)
    async def llm_error_handler(_: Request, exc: LLMError):
        log.error("llm error: %s", exc)
        return JSONResponse(status_code=502, content={"detail": str(exc)})

    @app.exception_handler(NoDataError)
    async def no_data_handler(_: Request, exc: NoDataError):
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    # ---- routes ----
    @app.get("/health")
    def health():
        return {"status": "ok", "provider": settings.llm_provider}

    @app.post("/api/upload", dependencies=auth)
    def upload(files: list[UploadFile] = File(...), session: Session = Depends(get_session)):
        max_bytes = settings.max_upload_mb * 1024 * 1024
        added, errors = [], []
        for f in files:
            name = f.filename or "upload.csv"
            if len(session.store.datasets) >= settings.max_files_per_session and not any(
                d.filename == name for d in session.store.datasets
            ):
                errors.append({"filename": name, "error": f"Limit of {settings.max_files_per_session} files reached."})
                continue
            content = f.file.read(max_bytes + 1)
            try:
                loaded = validate_csv(name, content, max_bytes, settings.max_rows_per_file)
                added.append(session.store.add(name, loaded).to_dict())
            except CSVValidationError as exc:
                errors.append({"filename": name, "error": str(exc)})
        if not added and errors:
            raise HTTPException(status_code=422, detail=errors)
        return {"datasets": added, "errors": errors}

    @app.get("/api/datasets", dependencies=auth)
    def list_datasets(session: Session = Depends(get_session)):
        return {"datasets": [d.to_dict() for d in session.store.datasets]}

    @app.delete("/api/datasets/{table}", dependencies=auth)
    def delete_dataset(table: str, session: Session = Depends(get_session)):
        if not session.store.remove(table):
            raise HTTPException(status_code=404, detail=f"Unknown table '{table}'.")
        return {"deleted": table}

    @app.post("/api/chat", response_model=ChatResponse, dependencies=auth)
    def chat(body: ChatRequest, session: Session = Depends(get_session)):
        agent = get_agent()
        with session.lock:
            return agent.run(session, body.message)

    @app.post("/api/chat/stream", dependencies=auth)
    def chat_stream(body: ChatRequest, session: Session = Depends(get_session)):
        """Server-sent events: one 'step' event per tool call, then 'final' (or 'error')."""
        agent = get_agent()
        events: queue.Queue = queue.Queue()

        def worker():
            try:
                with session.lock:
                    result = agent.run(session, body.message, on_event=lambda e: events.put(("step", e)))
                events.put(("final", result.model_dump()))
            except NoDataError as exc:
                events.put(("error", {"detail": str(exc)}))
            except LLMError as exc:
                events.put(("error", {"detail": str(exc)}))
            except Exception:  # noqa: BLE001
                log.exception("chat stream failed")
                events.put(("error", {"detail": "Unexpected error while analysing the data."}))
            finally:
                events.put(None)

        threading.Thread(target=worker, daemon=True).start()

        def stream():
            while (item := events.get()) is not None:
                kind, payload = item
                yield f"event: {kind}\ndata: {json.dumps(payload, default=str)}\n\n"

        return StreamingResponse(
            stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
        )

    @app.post("/api/anomalies", dependencies=auth)
    def anomalies(body: AnomalyRequest, session: Session = Depends(get_session)):
        store = session.store
        tables = [body.table] if body.table else store.tables()
        if not tables:
            raise HTTPException(status_code=400, detail="Upload at least one CSV file first.")
        try:
            return {"reports": [anomaly_mod.detect_anomalies(store.frame(t), t) for t in tables]}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc.args[0])) from None

    @app.get("/api/quality", dependencies=auth)
    def quality(session: Session = Depends(get_session)):
        store = session.store
        if not store.datasets:
            raise HTTPException(status_code=400, detail="Upload at least one CSV file first.")
        return {"reports": [quality_mod.quality_report(store.frame(t), t) for t in store.tables()]}

    @app.get("/api/report", dependencies=auth)
    def report(session: Session = Depends(get_session)):
        return PlainTextResponse(
            session.report_markdown(),
            media_type="text/markdown",
            headers={"Content-Disposition": 'attachment; filename="analysis-report.md"'},
        )

    @app.post("/api/reset", dependencies=auth)
    def reset(session: Session = Depends(get_session)):
        sessions.delete(session.id)
        return {"status": "reset"}

    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    return app


app = create_app()
