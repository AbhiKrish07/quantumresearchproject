"""Approved research plans are bounded, owner-scoped and used for execution."""
import json
from types import SimpleNamespace
from unittest.mock import patch
import pytest
from fastapi.testclient import TestClient
import agent
import db
import server


@pytest.fixture
def clients(tmp_path):
    with patch.object(db, "PATH", str(tmp_path / "app.db")), patch.object(server, "ACCESS_KEY", ""):
        db.init()
        with TestClient(server.app) as a, TestClient(server.app) as b:
            yield a, b


def test_plan_is_owner_scoped_and_bound_to_question(clients):
    a, b = clients
    payload = {"question": "Explain Bell states", "mode": "fast", "sub_questions": ["How is fidelity measured?"],
               "math_concepts": ["State fidelity"]}
    result = a.post("/api/research/plans", json=payload)
    assert result.status_code == 200
    pid = result.json()["plan_id"]
    assert b.get("/api/chat", params={"q": payload["question"], "plan_id": pid}).status_code == 404
    assert a.get("/api/chat", params={"q": "Different question", "plan_id": pid}).status_code == 404
    captured = []
    def research(question, mode, docs, owner, consent, approved, emit):
        captured.append((question, mode, approved))
        emit(agent="orchestrator", step="final", answer="Approved run", conversational=True)
    with patch.object(server, "_research_work", research):
        response = a.get("/api/chat", params={"q": payload["question"], "plan_id": pid})
    assert response.status_code == 200 and "Approved run" in response.text
    assert captured[0][1] == "fast"
    assert captured[0][2]["sub_questions"] == payload["sub_questions"]


def test_invalid_plans_are_rejected(clients):
    a, _ = clients
    base = {"question": "Explain Bell states", "sub_questions": ["What is fidelity?"]}
    for changes in ({"sub_questions": ["x"]}, {"sub_questions": ["Same question", "Same question"]},
                    {"experiment": {"kind": "vqe", "params": {"steps": 10000}}},
                    {"math_concepts": ["x"]}):
        assert a.post("/api/research/plans", json={**base, **changes}).status_code == 400


def test_approved_plan_skips_model_planner():
    class NoModels:
        def call(self, *args, **kwargs):
            raise AssertionError("No model calls expected without sources")
    events = []
    plan = {"sub_questions": ["How is fidelity measured?"], "math_concepts": [], "experiment": None}
    agent.orchestrate("Explain Bell states", NoModels(), lambda **e: events.append(e),
                      lambda queries: ([], []), "fast", approved_plan=plan)
    event = next(e for e in events if e.get("step") == "plan")
    assert event["model"] == "user-approved"
    assert event["sub_questions"] == plan["sub_questions"]
