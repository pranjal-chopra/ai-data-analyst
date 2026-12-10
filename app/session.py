"""In-memory sessions: one DataStore and one conversation history per browser session."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

from app.config import Settings
from app.data.store import DataStore


@dataclass
class Turn:
    question: str
    answer: str
    sql: str | None = None
    reasoning: str | None = None


@dataclass
class Session:
    id: str
    store: DataStore
    turns: list[Turn] = field(default_factory=list)
    last_used: float = field(default_factory=time.time)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def recent_messages(self, n_turns: int) -> list[dict]:
        """Compact chat history used as LLM context (final answers and SQL only)."""
        messages: list[dict] = []
        for t in self.turns[-n_turns:]:
            reply = t.answer + (f"\n[SQL used: {t.sql}]" if t.sql else "")
            messages.append({"role": "user", "content": t.question})
            messages.append({"role": "assistant", "content": reply})
        return messages

    def add_turn(self, turn: Turn) -> None:
        self.turns.append(turn)

    def report_markdown(self) -> str:
        out = ["# Analysis report", ""]
        out.append("## Datasets")
        for ds in self.store.datasets:
            out.append(f"- `{ds.table}` from {ds.filename}: {ds.rows:,} rows, {len(ds.columns)} columns")
        out.append("")
        for i, t in enumerate(self.turns, 1):
            out += [f"## {i}. {t.question}", "", t.answer, ""]
            if t.reasoning:
                out += [f"**Reasoning:** {t.reasoning}", ""]
            if t.sql:
                out += ["```sql", t.sql, "```", ""]
        return "\n".join(out)


class SessionManager:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._sessions: dict[str, Session] = {}
        self._lock = threading.Lock()

    def get(self, session_id: str) -> Session:
        with self._lock:
            self._purge_locked()
            session = self._sessions.get(session_id)
            if session is None:
                session = Session(id=session_id, store=DataStore(self.settings))
                self._sessions[session_id] = session
            session.last_used = time.time()
            return session

    def delete(self, session_id: str) -> None:
        with self._lock:
            self._sessions.pop(session_id, None)

    def _purge_locked(self) -> None:
        cutoff = time.time() - self.settings.session_ttl_minutes * 60
        for sid in [s for s, v in self._sessions.items() if v.last_used < cutoff]:
            del self._sessions[sid]
