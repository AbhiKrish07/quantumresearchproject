"""Regression tests for research jobs, evidence comparisons and review gates."""
import threading
import time
from unittest.mock import patch

from fastapi.testclient import TestClient
import jobs
import server
import store
from bench.adjudicate import evaluate


def wait_for(manager, jid, owner):
    for _ in range(200):
        j = manager.public(jid, owner)
        if j["status"] in ("completed", "failed", "cancelled"):
            return j
        time.sleep(.01)
    raise AssertionError("job timed out")


def test_research_job_survives_client_disconnect_and_is_private(tmp_path):
    manager = jobs.JobManager(db_path=tmp_path / "jobs.db")
    started, finish = threading.Event(), threading.Event()
    def work(question, mode, docs, owner, consent, plan, emit):
        started.set()
        assert finish.wait(3)
        emit(agent="writer", step="token", text="Result")
        emit(agent="orchestrator", step="final", answer="Result", experiments=[])
    try:
        with patch.object(jobs, "manager", manager), patch.object(server, "_research_work", work), \
             patch.object(server, "_persist") as persist:
            a, b = TestClient(server.app), TestClient(server.app)
            a.get("/api/me"); b.get("/api/me")
            response = a.post("/api/jobs", json={"kind":"research","prompt":"Explain Bell states","mode":"fast"})
            assert response.status_code == 200
            jid = response.json()["job_id"]
            assert started.wait(2)
            cookie = a.cookies.get("qr_guest")
            a.close()
            assert b.get("/api/jobs/" + jid).status_code == 404
            c = TestClient(server.app)
            c.cookies.set("qr_guest", cookie)
            assert c.get("/api/jobs/" + jid).status_code == 200
            finish.set()
            j = wait_for(manager, jid, "g:" + cookie)
            assert j["status"] == "completed"
            events = c.get("/api/jobs/" + jid + "/events?after=0").json()["events"]
            assert any(e.get("step") == "final" for e in events)
            assert "options" not in j
            persist.assert_called_once()
    finally:
        finish.set()
        manager._pool.shutdown(wait=True)


def test_interrupted_research_retry_preserves_options(tmp_path):
    path = tmp_path / "jobs.db"
    manager = jobs.JobManager(db_path=path)
    # Simulate an interrupted persisted job without executing it.
    with manager._lock:
        manager._jobs["a"*32] = dict(job_id="a"*32, kind="research", prompt="Q", owner="local",
            status="running", current_phase="plan", events=[], result=None, error=None,
            created_at=time.time(), started_at=time.time(), completed_at=None,
            cancel_requested=False, options={"mode":"deep", "docs":[{"id":"doc"}]})
        manager._save_locked(manager._jobs["a"*32])
    manager._pool.shutdown(wait=True)
    restored = jobs.JobManager(db_path=path)
    try:
        record = restored.get("a"*32, "local")
        assert record["status"] == "failed"
        assert record["options"]["mode"] == "deep"
        assert restored.public("a"*32, "other") is None
        assert "options" not in restored.public("a"*32, "local")
    finally: restored._pool.shutdown(wait=True)


def test_research_comparison_aligns_kinds_and_owners(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", str(tmp_path))
    payload = {"experiments":[{"kind":"vqe","params":{"n":2},"summary":{"energy":-1.0}},
                              {"kind":"grover","params":{"n":3},"summary":{"success":.9}}]}
    a = store.save("research", "A", payload, owner="research-test-a")
    b = store.save("research", "B", {"experiments":list(reversed(payload["experiments"]))}, owner="research-test-a")
    c = store.save("research", "C", payload, owner="research-test-b")
    result = store.compare([a,b,c], "research-test-a")
    assert len(result["runs"]) == 2
    assert result["runs"][0]["metrics"] == result["runs"][1]["metrics"]
    assert result["runs"][0]["metrics"]["vqe 1 energy"] == -1


def test_expert_review_requires_distinct_adjudicator():
    def row(reviewer, score, critical=False):
        return dict(case_id="c", answer_id="A", reviewer_id=reviewer, factuality=score,
            citation_entailment=2, calibration=2, critical_error=critical,
            rationale="checked", evidence=[{"quote":"test passage"}])
    assert evaluate(["c"], ["A"], [], [])["status"] == "pending_independent_review"
    reviews = [row("r1",3), row("r2",1,True)]
    assert evaluate(["c"], ["A"], reviews, [])["resolved"] == 0
    result = evaluate(["c"], ["A"], reviews, [row("r3",2)])
    assert result["resolved"] == 1
    assert result["summaries"]["A"]["means"]["factuality"] == 2
