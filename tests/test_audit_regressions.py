"""Offline regressions found in the connector and hardware integration audit."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
import backends
import mcp_server
import server
import llm


class HardwareAudit(unittest.TestCase):
    def test_braket_poll_uses_native_status_and_qubit_order(self):
        result = SimpleNamespace(measured_qubits=[0, 2], measurement_counts={"10": 3, "01": 2})
        job = SimpleNamespace(state=lambda: "COMPLETED", result=lambda: result)
        with patch.dict(backends._jobs, {"braket-test": dict(job=job, kind="braket", n=3, owner="alice", device="test")}):
            self.assertEqual(backends.job_status("braket-test", "alice")["counts"], {"100": 3, "001": 2})

    def test_iqm_injected_backend_and_owner_scoped_poll(self):
        circuit = {"n": 2, "gates": [{"g": "h", "q": [0]}]}
        job = SimpleNamespace(status=lambda: "DONE", result=lambda: SimpleNamespace(get_counts=lambda: {"01": 4}))
        device = SimpleNamespace(num_qubits=5, run=lambda qc, shots: job)
        try:
            with patch("qiskit.transpile", return_value=object()) as transpile:
                result = backends.submit_iqm(circuit, 4, backend=device, owner="alice")
            transpile.assert_called_once()
            jid = result["job_id"]
            self.assertEqual(len(jid), 32)
            self.assertEqual(backends.job_status(jid, "alice")["counts"], {"10": 4})
            self.assertEqual(backends.job_status(jid, "bob"), {"error": "unknown job"})
        finally:
            if "result" in locals(): backends._jobs.pop(result["job_id"], None)

    def test_http_requires_confirmation_and_bounds_shots(self):
        c = TestClient(server.app)
        circuit = {"n": 1, "gates": []}
        with patch.object(backends, "submit_iqm", side_effect=AssertionError("must not submit")):
            self.assertEqual(c.post("/api/hardware/run", json={"circuit": circuit, "backend": "iqm"}).status_code, 400)
            for shots in (0, -1, 20001):
                self.assertEqual(c.post("/api/hardware/run", json={"circuit": circuit, "backend": "iqm", "shots": shots, "confirm": True}).status_code, 422)

    def test_http_poll_cannot_read_another_owners_job(self):
        a, b = TestClient(server.app), TestClient(server.app)
        a.get("/api/me"); b.get("/api/me")
        owner = "g:" + a.cookies.get("qr_guest")
        jid = "audit-test-job"
        backends._jobs[jid] = dict(owner=owner, device="test", job=SimpleNamespace(status=lambda: "QUEUED"))
        try:
            self.assertEqual(a.get("/api/hardware/job/" + jid).status_code, 200)
            self.assertEqual(b.get("/api/hardware/job/" + jid).status_code, 404)
        finally: backends._jobs.pop(jid, None)


class McpAudit(unittest.TestCase):
    def test_http_rejects_oversized_body_and_busy_workers(self):
        c = TestClient(server.app)
        with patch.dict("os.environ", {"QRA_MCP_TOKEN": "test-token"}):
            headers = {"Authorization": "Bearer test-token"}
            self.assertEqual(c.post("/mcp", content=b"x" * 2_000_001, headers=headers).status_code, 413)
            for _ in range(4): self.assertTrue(server._mcp_slots.acquire(blocking=False))
            try:
                self.assertEqual(c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}, headers=headers).status_code, 429)
            finally:
                for _ in range(4): server._mcp_slots.release()

    def test_malformed_tool_names_and_nonfinite_numbers(self):
        for name in ([], {}, None, 1):
            response = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name}})
            self.assertEqual(response["error"]["code"], -32602)
        for value in (float("nan"), float("inf"), 2.5, True):
            with self.assertRaises(mcp_server.ToolError): mcp_server._num({"n": value}, "n", 1, 1, 20, True)


class CacheAudit(unittest.TestCase):
    def test_replay_and_model_caches_are_scoped_to_owner_and_consent(self):
        keys = [server.replay_key("research", "fast", "same question", owner, consent)
                for owner in ("alice", "bob") for consent in (False, True)]
        self.assertEqual(len(set(keys)), 4)
        router = llm.Router(); model_keys = []
        for owner in ("alice", "bob"):
            for consent in (False, True):
                a = llm.OWNER.set(owner); b = llm.REMOTE_CONSENT.set(consent)
                try: model_keys.append(router._ck("writer", "system", "question", False, {}))
                finally: llm.OWNER.reset(a); llm.REMOTE_CONSENT.reset(b)
        self.assertEqual(len(set(model_keys)), 4)


if __name__ == "__main__": unittest.main()
