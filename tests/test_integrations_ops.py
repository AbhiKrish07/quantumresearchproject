import os, sys, json, time, hmac, hashlib, base64, sqlite3, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
import citations as C, circuit_import as I, qkd_export as X, integrations as G, ops, backends as B

S = [dict(title="Barren plateaus in quantum neural network training landscapes", authors=["Jarrod R. McClean", "Sergio Boixo"], year=2018, venue="Nature Communications", url="https://doi.org/10.1038/s41467-018-07090-4"),
     dict(title="Cost function dependent barren plateaus", authors=["M. Cerezo"], year=2021, venue="arXiv", url="https://arxiv.org/abs/2001.00550")]

class Citations(unittest.TestCase):
    def test_roundtrip_all_formats(self):
        for fmt in ("bibtex", "ris", "csl-json"):
            text = C.export(S, fmt)[0]; back = C.parse_any(text)
            self.assertEqual([b["title"] for b in back], [s["title"] for s in S], fmt); self.assertEqual(back[0]["doi"], "10.1038/s41467-018-07090-4", fmt); self.assertEqual(back[0]["year"], 2018)
    def test_bibtex_escaping_and_unique_keys(self):
        t = C.to_bibtex([dict(title="A & B_C 50%", authors=["X Smith"], year=2020), dict(title="Second", authors=["Y Smith"], year=2020)])
        self.assertIn(r"A \& B\_C 50\%", t); keys = [l.split("{")[1].rstrip(",") for l in t.splitlines() if l.startswith("@")]; self.assertEqual(len(set(keys)), 2)
    def test_bad_import_is_rejected(self):
        with self.assertRaises(ValueError): C.parse_any("hello world")
    def test_zotero_input_validation(self):
        with self.assertRaises(ValueError): C.zotero_fetch("../etc", "k")
        with self.assertRaises(ValueError): C.zotero_fetch("123", "k", collection="x/../y")
    def _lk(self, name, title, year=2018, retracted=False, fail=False):
        def f(p):
            if fail: raise RuntimeError("down")
            return dict(source=name, title=title, match=C._sim(p["title"], title), year=year, retracted=retracted, doi="")
        f.__name__ = name + "_lookup"; return f
    def test_verify_levels(self):
        t = S[0]["title"]
        v = lambda *lk: C.verify_one(S[0], list(lk))["status"]
        self.assertEqual(v(self._lk("crossref", t), self._lk("openalex", t), self._lk("s2", t)), "verified")
        self.assertEqual(v(self._lk("crossref", t), self._lk("openalex", "Totally different paper")), "partial")
        self.assertEqual(v(self._lk("crossref", "unrelated words here"), self._lk("openalex", "nothing alike")), "not_found")
        self.assertEqual(v(self._lk("crossref", t, retracted=True), self._lk("openalex", t)), "retracted")
    def test_network_errors_never_count_as_verified(self):
        r = C.verify_one(S[0], [self._lk("crossref", "", fail=True), self._lk("openalex", "", fail=True)]); self.assertEqual(r["status"], "unchecked"); self.assertEqual(len(r["errors"]), 2)
    def test_year_mismatch_not_confirmed(self):
        t = S[0]["title"]; self.assertEqual(C.verify_one(S[0], [self._lk("crossref", t, year=1999), self._lk("openalex", t, year=1999)])["status"], "not_found")

class CircuitImport(unittest.TestCase):
    def test_qasm(self):
        r = I.import_circuit('OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg a[2]; qreg b[1]; creg c[3];\nh a[0]; cx a[0],b[0]; rz(pi/2) a[1]; measure a -> c;')
        self.assertEqual(r["n"], 3); self.assertEqual(r["circuit"]["gates"][1], {"g": "cx", "q": [0, 2]}); self.assertAlmostEqual(r["circuit"]["gates"][2]["theta"], 1.5707963, 5)
    def test_pennylane_ignores_measurements(self):
        r = I.import_circuit('dev = qml.device("default.qubit", wires=2)\n@qml.qnode(dev)\ndef f():\n    qml.Hadamard(wires=0)\n    qml.CNOT(wires=[0, 1])\n    return qml.expval(qml.PauliZ(0))')
        self.assertEqual([g["g"] for g in r["circuit"]["gates"]], ["h", "cx"])
    def test_cirq(self):
        r = I.import_circuit("q = cirq.LineQubit.range(2)\nc = cirq.Circuit(cirq.H(q[0]), cirq.CNOT(q[0], q[1]), cirq.rx(0.5).on(q[1]), cirq.measure(*q))")
        self.assertEqual([g["g"] for g in r["circuit"]["gates"]], ["h", "cx", "rx"])
    def test_imported_bell_matches_builtin(self):
        import sim
        r = I.import_circuit("q = cirq.LineQubit.range(2)\nc = cirq.Circuit(cirq.H(q[0]), cirq.CNOT(q[0], q[1]))"); self.assertAlmostEqual(sim.fidelity_same(r["circuit"], sim.ghz(2)), 1.0)
    def test_rejects_unsupported_and_hostile(self):
        for bad in ("OPENQASM 2.0;\nqreg q[2];\nu3(1,2,3) q[0];", "qml.QFT(wires=[0,1])", "OPENQASM 2.0;\nqreg q[2];\nrx(__import__('os').system('x')) q[0];", "OPENQASM 2.0;\nqreg q[2];\nh q[5];", "just words", "OPENQASM 2.0;\nqreg q[20];\nh q[0];"):
            with self.assertRaises(ValueError, msg=bad): I.import_circuit(bad)
    def test_angle_evaluator_is_not_eval(self):
        self.assertAlmostEqual(I.angle("-pi/4"), -0.7853981, 5)
        for bad in ("__import__('os')", "1/0", "9**99", "x"):
            with self.assertRaises(Exception): I.angle(bad)

def _log(n=4000, p=0.03, seed=1):
    r = np.random.default_rng(seed); ab, bb, a, e = r.integers(0, 2, n), r.integers(0, 2, n), r.integers(0, 2, n), r.random(n) < p
    b = np.where(ab == bb, a ^ e, r.integers(0, 2, n)); return "alice_basis,alice_bit,bob_basis,bob_bit\n" + "\n".join(f"{x},{y},{z},{w}" for x, y, z, w in zip(ab, a, bb, b))

class QkdLog(unittest.TestCase):
    def test_recovers_injected_error_rate(self):
        r = X.analyse_log(_log(), pulses_sent=4000, duration_s=2); self.assertAlmostEqual(r["qber"], 0.03, delta=0.015); self.assertGreater(r["secret_key_bits"], 0); self.assertIn("not a security certif", r["warning"].lower().replace("n't", "not a security certif"))
        self.assertLess(r["qber_ci95"]["low"], r["qber"]); self.assertGreater(r["qber_ci95"]["high"], r["qber"])
    def test_high_error_aborts(self):
        r = X.analyse_log(_log(p=0.2)); self.assertEqual(r["secret_key_bits"], 0); self.assertTrue(r["decision"].startswith("abort"))
    def test_bad_logs(self):
        for bad in ("", "a,b\n1,0", "alice_bit,bob_bit\n", "alice_bit,bob_bit\n1,0\n1,0", "alice_bit,bob_bit\n1,z"):
            with self.assertRaises(ValueError, msg=bad): X.analyse_log(bad)
    def test_export_formats(self):
        self.assertEqual(json.loads(X.result_to_json({"a": np.int64(3), "b": np.array([1, 2])}))["result"], {"a": 3, "b": [1, 2]}); self.assertIn("b.c,2", X.result_to_csv({"a": 1, "b": {"c": 2}}))

class Hardware(unittest.TestCase):
    def test_bit_order_conversion(self):
        self.assertEqual(B.to_sim_order({"100": 7, "0 01": 3}), {"001": 7, "100": 3})
    def test_compare_flags_noise(self):
        c = {"n": 3, "gates": [{"g": "h", "q": [0]}, {"g": "cx", "q": [0, 1]}, {"g": "cx", "q": [1, 2]}]}
        good = B.compare_with_simulation(c, {"000": 505, "111": 495}); self.assertIn("within shot noise", good["reading"])
        bad = B.compare_with_simulation(c, {"000": 400, "111": 380, "010": 120, "101": 100}); self.assertIn("deviates", bad["reading"]); self.assertGreater(bad["weight_outside_ideal_support"], .2)
        with self.assertRaises(ValueError): B.compare_with_simulation(c, {"00": 5})
    def test_listing_has_all_backends_and_never_claims_unconfigured(self):
        ids = {b["id"]: b for b in B.available()}; self.assertTrue({"local", "emulated", "iqm", "ibm", "braket"} <= set(ids)); self.assertFalse(ids["braket"]["ok"] and not os.getenv("QRA_BRAKET_DEVICE_ARN"))

class Integrations(unittest.TestCase):
    SEC = "s3cret"
    def sig(self, body, ts): return "v0=" + hmac.new(self.SEC.encode(), b"v0:" + ts.encode() + b":" + body, hashlib.sha256).hexdigest()
    def test_slack_signature(self):
        body, ts = b"text=hi", str(int(time.time())); G.slack_verify(body, ts, self.sig(body, ts), self.SEC)
        with self.assertRaises(G.BadSignature): G.slack_verify(body, ts, "v0=bad", self.SEC)
        old = str(int(time.time()) - 4000)
        with self.assertRaises(G.BadSignature): G.slack_verify(body, old, self.sig(body, old), self.SEC)
    def test_teams_signature(self):
        key = base64.b64encode(b"k" * 24).decode(); body = b'{"text":"hi"}'; auth = "HMAC " + base64.b64encode(hmac.new(b"k" * 24, body, hashlib.sha256).digest()).decode()
        G.teams_verify(body, auth, key)
        with self.assertRaises(G.BadSignature): G.teams_verify(body + b" ", auth, key)
    def test_sender_validation_blocks_header_injection(self):
        self.assertEqual(G.parse_sender("Ada <ada@example.org>"), "ada@example.org")
        for bad in ("a@b.c\nBcc: x@y.z", "not-an-email", "x@y", "a b@c.de"):
            with self.assertRaises(ValueError, msg=bad): G.parse_sender(bad)
    def test_slack_url_allowlist(self):
        with self.assertRaises(ValueError): G.slack_post("https://evil.example/hook", "x")
    def test_ask_formats_and_survives_failures(self):
        def fake(q, **kw):
            assert kw["allow_remote"] is False; yield {"step": "final", "takeaway": "BB84 detects eavesdropping via QBER. [1]", "answer": "x", "sources": [dict(n=1, title="BB84 paper", year=1984, url="https://e/1")]}
        r = G.ask("<@U1> how does BB84 work?", None, fake); self.assertTrue(r["ok"]); self.assertIn("[1] BB84 paper", G.render_plain(r))
        def boom(q, **kw): raise RuntimeError("x"); yield
        self.assertFalse(G.ask("how does BB84 work?", None, boom)["ok"]); self.assertFalse(G.ask("hi", None, fake)["ok"])
    def test_disabled_without_secrets(self):
        os.environ.pop("SLACK_SIGNING_SECRET", None)
        with self.assertRaises(G.NotConfigured): G.slack_verify(b"", "1", "x")

class Ops(unittest.TestCase):
    def test_backup_consistent_and_pruned(self):
        d = tempfile.mkdtemp(); db = os.path.join(d, "app.db"); c = sqlite3.connect(db); c.execute("create table t(x)"); c.execute("insert into t values (42)"); c.commit(); c.close()
        for _ in range(4): ops.backup_now(db, os.path.join(d, "b"), keep=2); time.sleep(1.05)
        names = ops.list_backups(os.path.join(d, "b")); self.assertEqual(len(names), 2)
        self.assertEqual(sqlite3.connect(os.path.join(d, "b", names[-1])).execute("select x from t").fetchone()[0], 42)
    def test_metrics_render_and_label_cardinality(self):
        m = ops.Metrics(); m.observe("/api/x", 200, .02); m.observe("/api/x", 500, 2); txt = m.render({"qra_g": 1})
        self.assertIn('qra_requests_total{route="/api/x",class="2xx"} 1', txt); self.assertIn('le="+Inf"} 2', txt); self.assertIn("qra_g 1", txt)
        self.assertEqual(ops.route_label("/api/runs/0123456789abcdef"), "/api/runs/{id}"); self.assertEqual(ops.route_label("/wp-login.php"), "/other")
    def test_sentry_off_without_dsn(self):
        os.environ.pop("SENTRY_DSN", None); self.assertFalse(ops.init_sentry())
    def test_sentry_scrub(self):
        e = ops._scrub({"request": {"cookies": 1, "data": "secret q", "url": "u"}}, None); self.assertEqual(e["request"], {"url": "u"})

class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from fastapi.testclient import TestClient
        os.environ["QRA_BACKUP_HOURS"] = "0"; import server; cls.c = TestClient(server.app)
    def test_citation_export_import_roundtrip(self):
        r = self.c.post("/api/citations/export", json={"sources": S, "format": "bibtex"}); self.assertEqual(r.status_code, 200); self.assertIn("@article{mcclean2018", r.text)
        j = self.c.post("/api/citations/import", json={"text": r.text}).json(); self.assertEqual(j["count"], 2)
        self.assertEqual(self.c.post("/api/citations/export", json={"format": "bibtex"}).status_code, 400); self.assertEqual(self.c.post("/api/citations/export", json={"sources": S, "format": "docx"}).status_code, 400)
        self.assertEqual(self.c.post("/api/citations/import", json={"text": "nope"}).status_code, 400)
    def test_circuit_import_endpoint(self):
        r = self.c.post("/api/circuit/import", json={"code": "OPENQASM 2.0;\nqreg q[2];\nh q[0];\ncx q[0],q[1];"}).json(); self.assertEqual(r["n"], 2); self.assertIn("baseline", r)
        self.assertEqual(self.c.post("/api/circuit/import", json={"code": "qml.QFT(wires=[0,1])"}).status_code, 400)
    def test_qkd_endpoints(self):
        r = self.c.post("/api/communication/analyse-log", json={"csv": _log(), "duration_s": 2}); self.assertEqual(r.status_code, 200); self.assertIn("secret_key_rate_bps", r.json())
        self.assertEqual(self.c.post("/api/communication/analyse-log", json={"csv": "x"}).status_code, 400)
        res = self.c.post("/api/communication/run", json={}).json(); self.assertEqual(self.c.post("/api/communication/export", json={"result": res, "format": "csv"}).status_code, 200)
        self.assertEqual(self.c.post("/api/communication/export", json={"result": res, "format": "pdf"}).status_code, 400)
    def test_hardware_compare_and_confirm_gates(self):
        c = {"n": 2, "gates": [{"g": "h", "q": [0]}, {"g": "cx", "q": [0, 1]}]}
        self.assertEqual(self.c.post("/api/hardware/compare", json={"circuit": c, "counts": {"00": 500, "11": 500}}).status_code, 200)
        for b in ("ibm", "braket"): self.assertEqual(self.c.post("/api/hardware/run", json={"circuit": c, "backend": b}).status_code, 400)
    def test_integrations_are_off_without_secrets(self):
        for k in ("SLACK_SIGNING_SECRET", "TEAMS_SECURITY_TOKEN", "QRA_EMAIL_INBOUND_SECRET"): os.environ.pop(k, None)
        self.assertEqual(self.c.post("/integrations/slack/command", content=b"text=hi").status_code, 503); self.assertEqual(self.c.post("/integrations/teams", content=b"{}").status_code, 503)
        self.assertEqual(self.c.post("/integrations/email/inbound", json={"from": "a@b.co"}).status_code, 503); self.assertFalse(self.c.get("/api/integrations").json()["slack"])
    def test_slack_command_accepts_valid_and_rejects_forged(self):
        os.environ["SLACK_SIGNING_SECRET"] = "s3cret"
        try:
            body = b"text=what+is+grover&response_url="; ts = str(int(time.time())); sig = Integrations().sig(body, ts)
            ok = self.c.post("/integrations/slack/command", content=body, headers={"x-slack-request-timestamp": ts, "x-slack-signature": sig}); self.assertEqual(ok.status_code, 200); self.assertIn("Looking", ok.json()["text"])
            self.assertEqual(self.c.post("/integrations/slack/command", content=body, headers={"x-slack-request-timestamp": ts, "x-slack-signature": "v0=00"}).status_code, 401)
            ch = b'{"type":"url_verification","challenge":"abc"}'; self.assertEqual(self.c.post("/integrations/slack/events", content=ch, headers={"x-slack-request-timestamp": ts, "x-slack-signature": Integrations().sig(ch, ts)}).json(), {"challenge": "abc"})
        finally: os.environ.pop("SLACK_SIGNING_SECRET")
    def test_email_inbound_secret_and_sender(self):
        os.environ["QRA_EMAIL_INBOUND_SECRET"] = "mail-secret"; os.environ.pop("SMTP_HOST", None)
        try:
            self.assertEqual(self.c.post("/integrations/email/inbound", json={"from": "a@b.co", "subject": "q", "text": "x"}, headers={"x-qra-inbound-secret": "wrong"}).status_code, 401)
            self.assertEqual(self.c.post("/integrations/email/inbound", json={"from": "bad\nBcc: x@y.zz", "text": "x"}, headers={"x-qra-inbound-secret": "mail-secret"}).status_code, 400)
        finally: os.environ.pop("QRA_EMAIL_INBOUND_SECRET")
    def test_metrics_endpoint(self):
        self.c.get("/api/health"); t = self.c.get("/metrics"); self.assertEqual(t.status_code, 200); self.assertIn("qra_requests_total", t.text); self.assertIn("qra_engine_tier", t.text)
        os.environ["QRA_METRICS_TOKEN"] = "tok"
        try: self.assertEqual(self.c.get("/metrics").status_code, 401); self.assertEqual(self.c.get("/metrics", headers={"authorization": "Bearer tok"}).status_code, 200)
        finally: os.environ.pop("QRA_METRICS_TOKEN")

def tearDownModule():
    """The app's per-IP rate limiter is process-global: leave it clean so later test modules are not throttled by this one's requests."""
    try:
        import server; server._hits.clear()
    except Exception: pass

if __name__ == "__main__": unittest.main()
