import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.data.store import DataStore
from app.data.validation import validate_csv
from app.main import create_app
from app.session import Session

SAMPLE_DIR = Path(__file__).resolve().parent.parent / "sample_data"

SALES_CSV = (
    "order_id,order_date,region,product,quantity,unit_price\n"
    "1,2024-01-05,East,Widget,2,10\n"
    "2,2024-01-20,West,Widget,1,10\n"
    "3,2024-02-03,East,Gadget,5,20\n"
    "4,2024-02-14,North,Gadget,1,20\n"
    "5,2024-03-01,East,Widget,3,10\n"
    "6,2024-03-09,West,Gadget,2,20\n"
    "7,2024-03-15,South,Widget,4,10\n"
    "8,2024-03-30,East,Gadget,1,20\n"
    "9,2024-04-02,West,Widget,2,10\n"
    "10,2024-04-18,East,Widget,900,10\n"
)


class ScriptedLLM:
    """Returns pre-baked replies in order; records what it was sent."""

    def __init__(self, replies):
        self.replies = [r if isinstance(r, str) else json.dumps(r) for r in replies]
        self.calls = []

    def complete(self, system, messages, max_tokens=2500):
        self.calls.append({"system": system, "messages": [dict(m) for m in messages]})
        return self.replies.pop(0)


@pytest.fixture
def settings():
    return Settings(anthropic_api_key="test", app_api_key="")


@pytest.fixture
def session(settings):
    s = Session(id="test-session", store=DataStore(settings))
    loaded = validate_csv("sales.csv", SALES_CSV.encode(), 10_000_000, 1_000_000)
    s.store.add("sales.csv", loaded)
    return s


@pytest.fixture
def client_factory(settings):
    def make(llm):
        return TestClient(create_app(settings, llm=llm))

    return make
