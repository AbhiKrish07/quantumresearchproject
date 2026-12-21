import os, sys, json, re, io, zipfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import mcp_server as M, qkd_theory as T, notes_export as N, noise_import as NI, llm
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def call(m, p=None, i=1): return M.handle({"jsonrpc": "2.0", "id": i, "method": m, "params": p or {}})
def tool(name, args): return call("tools/call", {"name": name, "arguments": args})["result"]

class Mcp(unittest.TestCase):
    def test_handshake_and_listing(self):
        r = call("initialize", {"protocolVersion": "2025-06-18"})["result"]; self.assertEqual(r["protocolVersion"], "2025-06-18"); self.assertIn("tools", r["capabilities"])
        self.assertEqual(call("initialize", {"protocolVersion": "1999-01-01"})["result"]["protocolVersion"], M.SUPPORTED[0])
        tools = call("tools/list")["result"]["tools"]; self.assertEqual(len(tools), 10)
        for t in tools: self.assertEqual(t["inputSchema"]["type"], "object"); self.assertTrue(t["description"])
    def test_protocol_errors(self):
        self.assertEqual(call("nope")["error"]["code"], -32601); self.assertEqual(M.handle({"id": 1})["error"]["code"], -32600); self.assertIsNone(M.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        self.assertEqual(M.handle_payload(b"{bad")[0], 400); self.assertEqual(M.handle_payload(b'{"jsonrpc":"2.0","method":"notifications/initialized"}')[0], 202); self.assertEqual(M.handle_payload(b"[]")[0], 400)
        self.assertEqual(call("tools/call", {"name": "ghost"})["error"]["code"], -32602)
    def test_tools_validate_inputs_and_never_crash(self):
        self.assertTrue(tool("qkd_simulate", {"transmissions": 5})["isError"]); self.assertTrue(tool("qkd_simulate", {"protocol": "x"})["isError"]); self.assertTrue(tool("qkd_simulate", {"bogus": 1})["isError"])
        self.assertTrue(tool("circuit_simulate", {})["isError"]); self.assertTrue(tool("circuit_simulate", {"code": "qml.QFT(wires=[0,1])"})["isError"]); self.assertTrue(tool("research_ask", {"question": "x"})["isError"])
        self.assertTrue(tool("qkd_simulate", {"eve_probability": True})["isError"])
    def test_tool_results(self):
        r = tool("qkd_simulate", {"protocol": "bb84", "transmissions": 512, "eve_probability": 1.0}); self.assertFalse(r["isError"]); self.assertLess(len(r["content"][0]["text"]), M.MAX_TEXT + 200)
        c = json.loads(tool("circuit_simulate", {"code": "OPENQASM 2.0;\nqreg q[2];\nh q[0];\ncx q[0],q[1];"})["content"][0]["text"]); self.assertAlmostEqual(c["top_probabilities"]["00"], .5, 5)
        self.assertIn("@article", tool("citations_export", {"sources": [{"title": "T", "authors": ["A B"], "year": 2020, "venue": "J"}]})["content"][0]["text"])
        th = json.loads(tool("qkd_theory", {"max_km": 100, "step_km": 50})["content"][0]["text"]); self.assertEqual(len(th["rows"]), 3)
    def test_stdio_roundtrip(self):
        inp = io.StringIO(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}) + "\n\n" + json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n"); out = io.StringIO(); M.serve_stdio(inp, out)
        self.assertEqual([json.loads(l)["id"] for l in out.getvalue().splitlines()], [1])
    def test_http_endpoint_is_locked_down(self):
        from fastapi.testclient import TestClient
        import server; c = TestClient(server.app); body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        os.environ.pop("QRA_MCP_TOKEN", None); self.assertEqual(c.post("/mcp", json=body).status_code, 503)
        os.environ["QRA_MCP_TOKEN"] = "tok-123"
        try:
            self.assertEqual(c.post("/mcp", json=body).status_code, 401); self.assertEqual(c.post("/mcp", json=body, headers={"Authorization": "Bearer wrong"}).status_code, 401)
            ok = c.post("/mcp", json=body, headers={"Authorization": "Bearer tok-123"}); self.assertEqual(ok.status_code, 200); self.assertEqual(len(ok.json()["result"]["tools"]), 10)
            self.assertEqual(c.post("/mcp", json=body, headers={"Authorization": "Bearer tok-123", "Origin": "https://evil.example"}).status_code, 403)
            self.assertEqual(c.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}, headers={"Authorization": "Bearer tok-123"}).status_code, 202)
            self.assertEqual(c.get("/mcp").status_code, 405)
        finally: os.environ.pop("QRA_MCP_TOKEN")

class OpenAICompat(unittest.TestCase):
    def setUp(self): self.old = {k: os.environ.get(k) for k in ("QRA_OPENAI_BASE_URL", "QRA_OPENAI_MODEL", "GROQ_API_KEY", "GEMINI_API_KEY")}; os.environ.update(GROQ_API_KEY="", GEMINI_API_KEY="")
    def tearDown(self):
        for k, v in self.old.items(): os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    def test_remote_classification(self):
        for url, remote in (("http://localhost:8000/v1", False), ("http://127.0.0.1:1/v1", False), ("http://10.1.2.3/v1", False), ("http://host.docker.internal:1234/v1", False), ("https://openrouter.ai/api/v1", True), ("http://8.8.8.8/v1", True)):
            os.environ["QRA_OPENAI_BASE_URL"] = url; self.assertEqual(llm.OpenAICompat("m").remote, remote, url)
    def test_rejects_bad_scheme_and_needs_config(self):
        os.environ["QRA_OPENAI_BASE_URL"] = "file:///etc/passwd"; self.assertFalse(llm.OpenAICompat("m").available())
        os.environ.pop("QRA_OPENAI_BASE_URL"); self.assertFalse(llm.OpenAICompat("m").available())
    def test_chain_placement_and_consent(self):
        os.environ.update(QRA_OPENAI_BASE_URL="https://openrouter.ai/api/v1", QRA_OPENAI_MODEL="m1"); r = llm.Router()
        self.assertNotIn("openai:m1", [str(p) for p in r.chain("router")])           # remote, no consent
        tok = llm.REMOTE_CONSENT.set(True)
        try: names = [str(p) for p in r.chain("router")]; self.assertLess(names.index("openai:m1"), names.index("local:bundled") if "local:bundled" in names else 99)
        finally: llm.REMOTE_CONSENT.reset(tok)
    def test_chat_uses_endpoint(self):
        import httpx
        os.environ["QRA_OPENAI_BASE_URL"] = "http://localhost:1/v1"; seen = {}
        class R:
            status_code = 200; headers = {}
            def json(s): return {"choices": [{"message": {"content": "hi"}}]}
        old = httpx.post; httpx.post = lambda url, **kw: (seen.update(url=url, body=kw["json"]) or R())
        try: self.assertEqual(llm.OpenAICompat("mm").chat("s", "u"), "hi")
        finally: httpx.post = old
        self.assertEqual(seen["url"], "http://localhost:1/v1/chat/completions"); self.assertEqual(seen["body"]["model"], "mm")

class Theory(unittest.TestCase):
    def test_known_thresholds(self):
        self.assertAlmostEqual(T.max_tolerable_qber(1.0), 0.110, places=3)       # Shor-Preskill 11%
        self.assertLess(T.max_tolerable_qber(1.16), T.max_tolerable_qber(1.0))
        self.assertAlmostEqual(T.plob(0.5), 1.0); self.assertAlmostEqual(T.secret_fraction(0, 1.0), 1.0)
    def test_rate_below_plob_and_decreasing(self):
        r = T.rate_vs_distance(200, 20); rows = r["rows"]
        for a, b in zip(rows, rows[1:]): self.assertGreaterEqual(a["bb84_rate_per_pulse"], b["bb84_rate_per_pulse"])
        for x in rows[1:]: self.assertLess(x["bb84_rate_per_pulse"], x["plob_bound_per_pulse"])
        json.dumps(r)                                                            # must be valid JSON (no inf)
        with self.assertRaises(ValueError): T.rate_vs_distance(5, 10)
    def test_simulator_agrees_with_theory(self):
        import communication as C
        res = C.run_bb84(transmissions=6000, channel_error=0.06, eve_probability=0.0, seed=3); st = res["stats"]
        q = st.get("qber") if "qber" in st else st.get("qber_estimate"); self.assertIsNotNone(q)
        chk = T.check_against_theory(q, max(50, int(st.get("tested", st.get("test_bits", 500)))), noise=0.06); self.assertTrue(chk["consistent"], chk)
    def test_eve_detected_by_theory_check(self):
        self.assertFalse(T.check_against_theory(0.02, 4000, 0.0, 1.0)["consistent"])

class Notes(unittest.TestCase):
    S = [dict(n=1, title="BB84: a/b?", authors=["C Bennett"], year=1984, url="https://x/1"), dict(n=2, title="Second", authors=[], year=2000, url="")]
    def test_links_and_files(self):
        f = N.build_notes("What is BB84?", "Bases [1] and QBER [2]; unknown [7].", self.S, "tl;dr", [{"kind": "mps_baseline", "summary": {"a": 1}}], created="2026-01-01")
        q = f["Question - What is BB84.md"]; self.assertIn("[[Source 1 - BB84 a b]]", q); self.assertIn("[7]", q); self.assertNotIn("[[Source 7", q); self.assertIn("mps_baseline", q)
        self.assertIn("Index.md", f); self.assertEqual(len([k for k in f if k.startswith("Source")]), 2)
        for k in f: self.assertFalse(re.search(r"[\\/:*?\"<>|]", k), k)
    def test_zip_and_traversal_guard(self):
        z = zipfile.ZipFile(io.BytesIO(N.zip_notes({"a.md": "x"}))); self.assertEqual(z.namelist(), ["a.md"])
        for bad in ("../x.md", "a/b.md", ".hidden"):
            with self.assertRaises(ValueError): N.zip_notes({bad: "x"})
    def test_hostile_titles_are_neutralised(self):
        f = N.build_notes("../../etc/passwd", "a [1]", [dict(n=1, title="../../x\\y", authors=["A"], year=1, url="u")]); N.zip_notes(f)
    def test_notion_config_and_blocks(self):
        for k in ("NOTION_TOKEN", "NOTION_PARENT_PAGE_ID"): os.environ.pop(k, None)
        with self.assertRaises(PermissionError): N.notion_push("t", "x")
        with self.assertRaises(ValueError): N.notion_push("t", "x", token="t", parent="not-an-id")
        b = N._blocks("# H\n\n" + "para " * 1000); self.assertEqual(b[0]["type"], "heading_1"); self.assertTrue(all(len(x[x["type"]]["rich_text"][0]["text"]["content"]) <= 1900 for x in b)); self.assertLessEqual(len(b), 95)

IBM = {"backend_name": "ibm_x", "gates": [{"gate": "sx", "qubits": [0], "parameters": [{"name": "gate_error", "value": 0.0003}]}, {"gate": "sx", "qubits": [1], "parameters": [{"name": "gate_error", "value": 0.0005}]},
       {"gate": "rz", "qubits": [0], "parameters": [{"name": "gate_error", "value": 0}]}, {"gate": "cx", "qubits": [0, 1], "parameters": [{"name": "gate_error", "value": 0.008}]}],
       "qubits": [[{"name": "T1", "value": 120, "unit": "us"}, {"name": "T2", "value": 90, "unit": "us"}, {"name": "readout_error", "value": 0.015}], [{"name": "T1", "value": 0.1, "unit": "ms"}, {"name": "readout_error", "value": 0.03}]]}
class Calibration(unittest.TestCase):
    def test_ibm_medians_and_units(self):
        p = NI.parse(IBM); self.assertAlmostEqual(p["p1"], 0.0004); self.assertAlmostEqual(p["p2"], 0.008); self.assertAlmostEqual(p["readout"], 0.0225); self.assertAlmostEqual(p["t1_us"], 110.0)   # rz excluded; 0.1 ms = 100 us
        self.assertIn("An emulation", p["note"])
    def test_iqm_and_flat(self):
        q = NI.parse({"observations": {"QB1.cz_gate_fidelity": 0.99, "QB2.cz_gate_fidelity": 0.98, "QB1.prx_gate_fidelity": 0.999, "QB1.readout_fidelity": 0.97}}); self.assertAlmostEqual(q["p2"], 0.015, 4); self.assertAlmostEqual(q["readout"], 0.03, 4)
        self.assertEqual(NI.parse({"p1": .001, "p2": .01, "readout": .02})["coupling"], "linear")
    def test_rejects_bad_data(self):
        for bad in ({"p1": 2, "p2": .01, "readout": .01}, {"p1": .1}, {"p1": float("nan"), "p2": .1, "readout": .1}, {"p1": True, "p2": .1, "readout": .1}, [], "x"):
            with self.assertRaises(ValueError, msg=str(bad)): NI.parse(bad)
    def test_noisier_profile_gives_lower_fidelity(self):
        import backends
        c = {"n": 3, "gates": [{"g": "h", "q": [0]}, {"g": "cx", "q": [0, 1]}, {"g": "cx", "q": [1, 2]}]}
        good = lambda cts: (cts.get("000", 0) + cts.get("111", 0)) / sum(cts.values())
        clean = good(backends.run_emulated(c, 4000, NI.validate(dict(p1=.0001, p2=.001, readout=.005, source="x")))["counts"]); dirty = good(backends.run_emulated(c, 4000, NI.validate(dict(p1=.01, p2=.08, readout=.08, source="x")))["counts"])
        self.assertGreater(clean, dirty + .1)
    def test_api(self):
        from fastapi.testclient import TestClient
        import server; c = TestClient(server.app)
        self.assertEqual(c.post("/api/hardware/noise-profile", json={"calibration": IBM}).status_code, 200); self.assertEqual(c.post("/api/hardware/noise-profile", json={"calibration": {"p1": 9}}).status_code, 400)
        circ = {"n": 2, "gates": [{"g": "h", "q": [0]}, {"g": "cx", "q": [0, 1]}]}; prof = c.post("/api/hardware/noise-profile", json={"calibration": IBM}).json()
        self.assertEqual(c.post("/api/hardware/run", json={"circuit": circ, "backend": "emulated", "noise_profile": prof}).status_code, 200)
        self.assertEqual(c.post("/api/hardware/run", json={"circuit": circ, "backend": "emulated", "noise_profile": {"p1": 5, "p2": 0, "readout": 0}}).status_code, 400)

class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from fastapi.testclient import TestClient
        os.environ["QRA_BACKUP_HOURS"] = "0"; import server; cls.c = TestClient(server.app)
    def test_notes_and_theory_endpoints(self):
        r = self.c.post("/api/notes/export", json={"question": "Q?", "answer": "A [1]", "sources": Notes.S}); self.assertEqual(r.status_code, 200); self.assertTrue(zipfile.ZipFile(io.BytesIO(r.content)).namelist())
        self.assertEqual(self.c.post("/api/notes/export", json={}).status_code, 400); os.environ.pop("NOTION_TOKEN", None); self.assertEqual(self.c.post("/api/notes/notion", json={"question": "Q", "answer": "A"}).status_code, 503)
        self.assertEqual(self.c.post("/api/communication/theory", json={"max_km": 100, "step_km": 50}).status_code, 200); self.assertEqual(self.c.post("/api/communication/theory", json={"observed_qber": .1}).status_code, 400)
        self.assertTrue(self.c.post("/api/communication/theory", json={"observed_qber": .125, "n_tested": 2000, "eve": .5}).json()["consistent"]); self.assertEqual(self.c.post("/api/communication/theory", json={"max_km": 99999}).status_code, 422)

class Observability(unittest.TestCase):
    def test_configs_parse_and_reference_real_metrics(self):
        import yaml; dep = os.path.join(HERE, "deploy")
        for f in ("prometheus.yml", "alerts.yml", "docker-compose.observability.yml", "grafana/provisioning/datasources/prometheus.yml", "grafana/provisioning/dashboards/dashboards.yml"): yaml.safe_load(open(os.path.join(dep, f)))
        dash = json.load(open(os.path.join(dep, "grafana/dashboards/qubit-research.json"))); self.assertGreaterEqual(len(dash["panels"]), 8)
        import ops; txt = ops.METRICS.render({"qra_engine_tier": 1, "qra_runs_saved": 1, "qra_backup_count": 0, "qra_last_backup_age_seconds": -1}); ops.METRICS.observe("/x", 200, .1); txt = ops.METRICS.render({"qra_engine_tier": 1, "qra_runs_saved": 1, "qra_backup_count": 0, "qra_last_backup_age_seconds": -1})
        exported = set(re.findall(r"^(qra_\w+?)(?:_bucket|_sum|_count)?[{ ]", txt, re.M))
        used = set()
        for blob in [open(os.path.join(dep, "alerts.yml")).read(), json.dumps(dash)]: used |= set(re.findall(r"\b(qra_[a-z_]+?)(?:_bucket)?\b(?=[{\[ )\"]|$)", blob))
        self.assertTrue(used, "no metrics referenced"); self.assertFalse({u for u in used if u not in exported and not u.startswith("qra_request_seconds")}, used - exported)
    def test_metrics_endpoint_exports_backup_gauges(self):
        from fastapi.testclient import TestClient
        import server; t = TestClient(server.app).get("/metrics").text; self.assertIn("qra_last_backup_age_seconds", t); self.assertIn("qra_backup_count", t)

def tearDownModule():
    """The app's per-IP rate limiter is process-global: leave it clean so later test modules are not throttled by this one's requests."""
    try:
        import server; server._hits.clear()
    except Exception: pass

if __name__ == "__main__": unittest.main()
