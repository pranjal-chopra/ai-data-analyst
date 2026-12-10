import pytest

from app.agent import AnalystAgent, NoDataError, parse_action
from app.config import Settings
from app.data.store import DataStore
from app.session import Session
from tests.conftest import ScriptedLLM

SQL_TOP = (
    "SELECT region, SUM(quantity * unit_price) AS revenue FROM sales "
    "GROUP BY region ORDER BY revenue DESC"
)


def final(**extra):
    return {"action": "final", "answer": "ok", "reasoning": "r", **extra}


def test_parse_action_handles_fences_and_rejects_garbage():
    assert parse_action('```json\n{"action": "final", "answer": "x"}\n```')["action"] == "final"
    with pytest.raises(Exception):
        parse_action("no json here")
    with pytest.raises(Exception):
        parse_action('{"action": "drop_database"}')


def test_sql_then_final_with_chart(session, settings):
    llm = ScriptedLLM(
        [
            {"action": "run_sql", "purpose": "revenue by region", "sql": SQL_TOP},
            final(
                answer="East leads.",
                sql=SQL_TOP,
                chart={"type": "bar", "title": "Revenue by region", "x": "region", "y": ["revenue"]},
            ),
        ]
    )
    result = AnalystAgent(llm, settings).run(session, "Which region generated the highest revenue?")
    assert result.answer == "East leads."
    assert result.chart["labels"][0] == "East"  # 9,000+... East is the largest
    assert result.chart["datasets"][0]["data"][0] > result.chart["datasets"][0]["data"][-1]
    assert [t.action for t in result.trace] == ["run_sql"]
    assert result.table["total_rows"] == 4


def test_agent_recovers_from_sql_error(session, settings):
    llm = ScriptedLLM(
        [
            {"action": "run_sql", "sql": "SELECT nope FROM sales"},
            {"action": "run_sql", "sql": "SELECT COUNT(*) AS n FROM sales"},
            final(answer="10 orders"),
        ]
    )
    result = AnalystAgent(llm, settings).run(session, "How many orders?")
    assert [t.status for t in result.trace] == ["error", "ok"]
    assert "SQL error" in llm.calls[1]["messages"][-1]["content"]


def test_agent_blocks_unsafe_sql(session, settings):
    llm = ScriptedLLM([{"action": "run_sql", "sql": "DROP TABLE sales"}, final(answer="refused")])
    result = AnalystAgent(llm, settings).run(session, "drop it")
    assert result.trace[0].status == "error"
    assert session.store.tables() == ["sales"]


def test_agent_retries_invalid_json(session, settings):
    llm = ScriptedLLM(["I think the answer is 42", final(answer="fixed")])
    result = AnalystAgent(llm, settings).run(session, "hi")
    assert result.answer == "fixed"
    assert result.trace[0].action == "invalid_reply"


def test_anomaly_tool_attaches_report(session, settings):
    llm = ScriptedLLM([{"action": "detect_anomalies", "table": None}, final(answer="Row 10 is extreme.")])
    result = AnalystAgent(llm, settings).run(session, "Detect anomalies")
    assert result.anomalies[0]["total_flagged"] >= 1


def test_conversation_context_is_passed_forward(session, settings):
    llm = ScriptedLLM([final(answer="First answer", sql="SELECT 1"), final(answer="Second")])
    agent = AnalystAgent(llm, settings)
    agent.run(session, "Q1")
    agent.run(session, "and by month?")
    sent = llm.calls[1]["messages"]
    assert [m["role"] for m in sent] == ["user", "assistant", "user"]
    assert "First answer" in sent[1]["content"] and "SELECT 1" in sent[1]["content"]


def test_step_limit_returns_graceful_message(session):
    settings = Settings(agent_max_steps=2)
    llm = ScriptedLLM([{"action": "data_quality"}, {"action": "data_quality"}])
    result = AnalystAgent(llm, settings).run(session, "loop forever")
    assert "step limit" in result.answer.lower()


def test_requires_data(settings):
    empty = Session(id="empty-session", store=DataStore(settings))
    with pytest.raises(NoDataError):
        AnalystAgent(ScriptedLLM([]), settings).run(empty, "hello")
