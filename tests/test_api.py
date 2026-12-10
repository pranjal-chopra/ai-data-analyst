import json
from pathlib import Path

from tests.conftest import SALES_CSV, ScriptedLLM

H = {"X-Session-Id": "session-12345678"}


def upload(client, name="sales.csv", content=SALES_CSV):
    return client.post("/api/upload", files=[("files", (name, content.encode(), "text/csv"))], headers=H)


def test_health_and_session_header_required(client_factory):
    c = client_factory(ScriptedLLM([]))
    assert c.get("/health").json()["status"] == "ok"
    assert c.get("/api/datasets").status_code == 400


def test_upload_list_delete(client_factory):
    c = client_factory(ScriptedLLM([]))
    r = upload(c)
    assert r.status_code == 200
    ds = r.json()["datasets"][0]
    assert ds["table"] == "sales" and ds["rows"] == 10
    assert len(c.get("/api/datasets", headers=H).json()["datasets"]) == 1
    assert c.delete("/api/datasets/sales", headers=H).status_code == 200
    assert c.delete("/api/datasets/sales", headers=H).status_code == 404


def test_upload_rejects_bad_file_and_keeps_good_one(client_factory):
    c = client_factory(ScriptedLLM([]))
    r = c.post(
        "/api/upload",
        files=[("files", ("bad.txt", b"x", "text/plain")), ("files", ("ok.csv", SALES_CSV.encode(), "text/csv"))],
        headers=H,
    )
    body = r.json()
    assert len(body["datasets"]) == 1 and len(body["errors"]) == 1
    assert c.post("/api/upload", files=[("files", ("bad.txt", b"x", "text/plain"))], headers=H).status_code == 422


def test_chat_end_to_end_and_report(client_factory):
    llm = ScriptedLLM(
        [
            {"action": "run_sql", "sql": "SELECT region, COUNT(*) AS n FROM sales GROUP BY region ORDER BY n DESC"},
            {"action": "final", "answer": "East has the most orders.", "reasoning": "Counted rows by region.",
             "sql": "SELECT 1", "chart": {"type": "pie", "x": "region", "y": ["n"]}},
        ]
    )
    c = client_factory(llm)
    upload(c)
    r = c.post("/api/chat", json={"message": "Which region has most orders?"}, headers=H)
    assert r.status_code == 200
    body = r.json()
    assert body["answer"].startswith("East") and body["chart"]["type"] == "pie"
    report = c.get("/api/report", headers=H)
    assert "Which region has most orders?" in report.text


def test_chat_without_data_is_400(client_factory):
    c = client_factory(ScriptedLLM([]))
    assert c.post("/api/chat", json={"message": "hi"}, headers=H).status_code == 400


def test_stream_emits_steps_then_final(client_factory):
    llm = ScriptedLLM([{"action": "data_quality"}, {"action": "final", "answer": "done"}])
    c = client_factory(llm)
    upload(c)
    with c.stream("POST", "/api/chat/stream", json={"message": "check quality"}, headers=H) as r:
        text = "".join(r.iter_text())
    assert "event: step" in text and "event: final" in text
    final_payload = text.split("event: final\ndata: ")[1].split("\n\n")[0]
    assert json.loads(final_payload)["answer"] == "done"


def test_anomaly_and_quality_endpoints(client_factory):
    c = client_factory(ScriptedLLM([]))
    upload(c)
    a = c.post("/api/anomalies", json={}, headers=H).json()["reports"][0]
    assert a["total_flagged"] >= 1
    q = c.get("/api/quality", headers=H).json()["reports"][0]
    assert q["table"] == "sales"


def test_api_key_enforced():
    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.main import create_app

    c = TestClient(create_app(Settings(app_api_key="secret"), llm=ScriptedLLM([])))
    assert c.get("/api/datasets", headers=H).status_code == 401
    assert c.get("/api/datasets", headers={**H, "X-API-Key": "secret"}).status_code == 200


def test_sample_data_loads(client_factory):
    c = client_factory(ScriptedLLM([]))
    root = Path(__file__).resolve().parent.parent / "sample_data"
    files = [("files", (p.name, p.read_bytes(), "text/csv")) for p in sorted(root.glob("*.csv"))]
    r = c.post("/api/upload", files=files, headers=H)
    assert {d["table"] for d in r.json()["datasets"]} == {"customers", "sales"}
