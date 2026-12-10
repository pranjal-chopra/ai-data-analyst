"""Agent loop: the LLM plans, tools run, observations flow back until a final answer."""
from __future__ import annotations

import json
import logging
import re
import time
from typing import Callable

import pandas as pd

from app.analysis import anomaly as anomaly_mod
from app.analysis import quality as quality_mod
from app.analysis.charts import ChartError, build_chart
from app.analysis.sql_guard import SQLGuardError
from app.config import Settings
from app.data.store import SQLExecutionError, frame_preview
from app.llm.base import LLMClient
from app.prompts import build_system_prompt
from app.schemas import ChatResponse, TraceStep
from app.session import Session, Turn

log = logging.getLogger("agent")

ACTIONS = {"run_sql", "detect_anomalies", "data_quality", "final"}
MAX_OBSERVATION_CHARS = 6000


class NoDataError(RuntimeError):
    pass


class ActionParseError(ValueError):
    pass


def parse_action(raw: str) -> dict:
    match = re.search(r"\{.*\}", raw or "", re.DOTALL)
    if not match:
        raise ActionParseError("no JSON object found")
    try:
        obj = json.loads(match.group(0))
    except json.JSONDecodeError as exc:
        raise ActionParseError(f"invalid JSON ({exc.msg})") from None
    if not isinstance(obj, dict) or obj.get("action") not in ACTIONS:
        raise ActionParseError(f"'action' must be one of {sorted(ACTIONS)}")
    return obj


def frame_observation(df: pd.DataFrame, n: int) -> str:
    text = f"rows={len(df)} columns={list(df.columns)}\n{df.head(n).to_csv(index=False)}"
    if len(df) > n:
        text += f"... {len(df) - n} more rows not shown"
    return text[:MAX_OBSERVATION_CHARS]


class AnalystAgent:
    def __init__(self, llm: LLMClient, settings: Settings):
        self.llm = llm
        self.settings = settings

    def run(
        self,
        session: Session,
        question: str,
        on_event: Callable[[dict], None] | None = None,
    ) -> ChatResponse:
        started = time.perf_counter()
        store = session.store
        if not store.datasets:
            raise NoDataError("Upload at least one CSV file before asking questions.")

        system = build_system_prompt(store.schema_text(), self.settings.agent_max_steps)
        messages = session.recent_messages(self.settings.history_turns)
        messages.append({"role": "user", "content": f"{question}\n\n(Reply with one JSON action object only, no other text.)"})

        trace: list[TraceStep] = []
        state = {"last_df": None, "anomalies": [], "quality": [], "tool_ok": 0, "nudged": False}

        def record(step: TraceStep) -> None:
            trace.append(step)
            if on_event:
                on_event(step.model_dump())

        for step_no in range(1, self.settings.agent_max_steps + 1):
            if step_no == self.settings.agent_max_steps:
                messages[-1]["content"] += "\n\nTool budget used up. Reply now with the final action."

            raw = self.llm.complete(system, messages)
            messages.append({"role": "assistant", "content": raw})

            try:
                action = parse_action(raw)
            except ActionParseError as exc:
                record(TraceStep(step=step_no, action="invalid_reply", status="error", summary=str(exc)))
                messages.append(
                    {"role": "user", "content": f"OBSERVATION: your reply was rejected ({exc}). Reply with one valid JSON object."}
                )
                continue

            if action["action"] == "final":
                if state["tool_ok"] == 0 and not state["nudged"]:
                    state["nudged"] = True
                    record(TraceStep(step=step_no, action="rejected_final", status="error", summary="answered without running a tool"))
                    messages.append(
                        {
                            "role": "user",
                            "content": "OBSERVATION: you answered without running any query. Never state figures you have not retrieved. "
                            "Run a query first. If the question truly cannot be answered from the data, send the final action again and say so.\n\n"
                            "Reply with one JSON action object only.",
                        }
                    )
                    continue
                return self._finalize(action, session, question, state, trace, started)

            observation = self._execute(action, session, state, step_no, record)
            messages.append({"role": "user", "content": f"OBSERVATION:\n{observation}\n\nReply with one JSON action object only."})

        log.warning("agent hit step limit without a final answer")
        return ChatResponse(
            answer="I could not finish this analysis within the step limit. Try a more specific question.",
            trace=trace,
            warnings=["Step limit reached."],
            elapsed_ms=int((time.perf_counter() - started) * 1000),
        )

    # ---- tools ----
    def _execute(self, action: dict, session: Session, state: dict, step_no: int, record) -> str:
        kind = action["action"]
        store = session.store
        n = self.settings.llm_rows_preview

        if kind == "run_sql":
            sql = str(action.get("sql") or "")
            purpose = action.get("purpose")
            try:
                df = store.run_sql(sql)
            except (SQLGuardError, SQLExecutionError) as exc:
                record(TraceStep(step=step_no, action=kind, purpose=purpose, sql=sql, status="error", summary=str(exc)[:300]))
                return f"SQL error: {exc}. Fix the query and try again."
            state["last_df"] = df
            state["tool_ok"] += 1
            record(TraceStep(step=step_no, action=kind, purpose=purpose, sql=sql, summary=f"{len(df)} rows"))
            return frame_observation(df, n)

        tables = self._pick_tables(action.get("table"), store.tables())
        if not tables:
            record(TraceStep(step=step_no, action=kind, status="error", summary=f"Unknown table {action.get('table')!r}"))
            return f"Unknown table. Available tables: {store.tables()}"

        parts = []
        if kind == "detect_anomalies":
            cols = action.get("columns") if isinstance(action.get("columns"), list) else None
            for t in tables:
                report = anomaly_mod.detect_anomalies(store.frame(t), t, cols)
                state["anomalies"].append(report)
                parts.append(anomaly_mod.summarise(report))
            record(TraceStep(step=step_no, action=kind, summary=f"{sum(r['total_flagged'] for r in state['anomalies'])} values flagged"))
        else:  # data_quality
            for t in tables:
                report = quality_mod.quality_report(store.frame(t), t)
                state["quality"].append(report)
                parts.append(quality_mod.summarise(report))
            record(TraceStep(step=step_no, action=kind, summary=f"{sum(len(r['issues']) for r in state['quality'])} issues"))
        state["tool_ok"] += 1
        return "\n\n".join(parts)[:MAX_OBSERVATION_CHARS]

    @staticmethod
    def _pick_tables(requested, available: list[str]) -> list[str]:
        if not requested:
            return available
        return [requested] if requested in available else []

    # ---- final answer ----
    def _finalize(self, action: dict, session: Session, question: str, state: dict, trace, started) -> ChatResponse:
        store = session.store
        warnings: list[str] = []
        answer = str(action.get("answer") or "").strip() or "No answer text was produced."
        sql = action.get("sql") or None
        pandas_code = action.get("pandas") or None

        chart = None
        spec = action.get("chart")
        if isinstance(spec, dict):
            try:
                if spec.get("sql"):
                    chart_df = store.run_sql(str(spec["sql"]))
                elif state["last_df"] is not None:
                    chart_df = state["last_df"]
                else:
                    raise ChartError("no query result is available to plot")
                chart = build_chart(spec, chart_df)
            except (SQLGuardError, SQLExecutionError, ChartError) as exc:
                warnings.append(f"Chart skipped: {exc}")

        last_df = state["last_df"]
        follow_ups = [str(f) for f in (action.get("follow_ups") or []) if isinstance(f, str)][:3]
        session.add_turn(Turn(question=question, answer=answer, sql=sql, reasoning=action.get("reasoning")))

        return ChatResponse(
            answer=answer,
            reasoning=action.get("reasoning"),
            sql=sql,
            pandas=pandas_code,
            chart=chart,
            table=frame_preview(last_df, self.settings.ui_rows_preview) if last_df is not None else None,
            anomalies=state["anomalies"] or None,
            quality=state["quality"] or None,
            follow_ups=follow_ups,
            trace=trace,
            warnings=warnings,
            elapsed_ms=int((time.perf_counter() - started) * 1000),
        )
