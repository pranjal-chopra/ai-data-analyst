from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


class AnomalyRequest(BaseModel):
    table: str | None = None


class TraceStep(BaseModel):
    step: int
    action: str
    purpose: str | None = None
    sql: str | None = None
    status: str = "ok"  # ok | error
    summary: str = ""


class ChatResponse(BaseModel):
    answer: str
    reasoning: str | None = None
    sql: str | None = None
    pandas: str | None = None
    chart: dict[str, Any] | None = None
    table: dict[str, Any] | None = None
    anomalies: list[dict[str, Any]] | None = None
    quality: list[dict[str, Any]] | None = None
    follow_ups: list[str] = []
    trace: list[TraceStep] = []
    warnings: list[str] = []
    elapsed_ms: int = 0
