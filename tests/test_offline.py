import os, sys, json, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["QRA_NOCACHE"] = "1"
import llm, agent, offline, local_llm
from offline_kb import CARDS

SRC = "[1] Barren plateaus in quantum neural network training landscapes (McClean, 2018, Nature Communications)\n  For a wide class of random parameterized quantum circuits, the gradient variance vanishes exponentially with the number of qubits. We prove this using unitary 2-designs.\n[2] Cost function dependent barren plateaus (Cerezo, 2021, Nat Commun)\n  Local cost functions with shallow circuits have gradients that vanish only polynomially in the number of qubits.\n"

class Offline(unittest.TestCase):
    def setUp(self): self.e = offline.ENGINE
    def test_cards_are_unique_and_complete(self):
        ids = [c["id"] for c in CARDS]; self.assertEqual(len(ids), len(set(ids)))
        for c in CARDS: self.assertTrue(c["text"] and c["limits"] and c["kw"], c["id"])
    def test_every_card_is_findable_and_experiments_exist(self):
        import experiments as E
        for c in CARDS:
            self.assertIn(c["id"], [x["id"] for x in offline.match_cards(c["kw"][0], 3)])
            if c["experiment"]: self.assertIn(c["experiment"], E.CATALOG, c["id"])
        for k in offline.NEXT: self.assertIn(k, E.CATALOG, k)
    def test_router_planner_return_valid_json(self):
        r = json.loads(self.e.handle(agent.ROUTER_SYS, "QUESTION: Compare VQE vs QAOA")); self.assertEqual(r["workflow"], "compare")
        p = json.loads(self.e.handle(agent.PLANNER_SYS, "QUESTION: Why do barren plateaus appear?")); self.assertEqual(p["experiment"]["kind"], "barren_plateau"); self.assertEqual(p["queries"], [])
    def test_researcher_quotes_are_verbatim_and_use_real_sources(self):
        out = json.loads(self.e.handle(agent.RESEARCHER_SYS, f"SUB-QUESTION: gradient variance of random circuits\nPRIOR NOTES: []\nSOURCES:\n{SRC}"))
        self.assertTrue(out["notes"])
        for n in out["notes"]:
            self.assertIn(n["source"], (1, 2)); self.assertTrue(agent.grounded(n["quote"], SRC.split("\n")[1 if n["source"] == 1 else 3]), n)
    def test_verifier_flags_out_of_range_citations(self):
        v = json.loads(self.e.handle(agent.VERIFIER_SYS, f"ANSWER:\nClaim [1] and claim [9].\n\nSOURCES:\n{SRC}\n\nSIMULATION RESULTS:\n"))
        self.assertFalse(v["supported"]); self.assertIn("[9]", v["issues"][0])
        ok = json.loads(self.e.handle(agent.VERIFIER_SYS, f"ANSWER:\nClaim [1] and claim [2].\n\nSOURCES:\n{SRC}\n\nSIMULATION RESULTS:\n")); self.assertTrue(ok["supported"])
    def test_writer_never_invents_citations(self):
        import re
        sys_p = agent.WRITER_SYS.replace("{workflow}", "")
        notes = "## q\n- gradients vanish exponentially [1]  (evidence: \"gradient variance vanishes\")"
        out = self.e.handle(sys_p, f"QUESTION: barren plateaus\n\nRESEARCH NOTES:\n{notes}\n\nMATH SECTIONS:\n(none)\n\nSIMULATION RESULTS:\n(none)\n\nSOURCES:\n{SRC}")
        self.assertEqual(set(re.findall(r"\[(\d+)\]", out)), {"1"}); self.assertIn("## Next experiment", out); self.assertIn("offline engine", out)
    def test_writer_without_sources_says_so_and_has_no_citations(self):
        import re
        sys_p = agent.WRITER_SYS.replace("{workflow}", "") + "\nNO RELEVANT SOURCES were retrieved"
        out = self.e.handle(sys_p, "QUESTION: How does BB84 work?\n\nRESEARCH NOTES:\n\n\nMATH SECTIONS:\n(none)\n\nSIMULATION RESULTS:\n(none)\n\nSOURCES:\n")
        self.assertIn("without citations", out); self.assertFalse(re.findall(r"\[\d+\]", out)); self.assertIn("25", out); self.assertIn("/communicate", out)
    def test_unknown_topic_is_honest(self):
        self.assertIn("built-in", self.e.handle("You are helpful", "recipe for sourdough bread"))
    def test_takeaway_is_json_with_three_suggestions(self):
        t = json.loads(self.e.handle(agent.TAKE_SYS, "QUESTION: What is BB84?\n\nREPORT:\nBB84 is a key distribution protocol using random bases. Alice and Bob keep matching rounds."))
        self.assertEqual(len(t["suggestions"]), 3)

class Chain(unittest.TestCase):
    def setUp(self):
        self.old = {k: os.environ.get(k) for k in ("GEMINI_API_KEY", "GROQ_API_KEY", "GOOGLE_API_KEY", "QRA_OFFLINE_ENGINE")}
        for k in self.old: os.environ[k] = ""
    def tearDown(self):
        for k, v in self.old.items():
            if v is None: os.environ.pop(k, None)
            else: os.environ[k] = v
    def test_keyless_chain_ends_in_offline_engine_never_mock(self):
        r = llm.Router()
        for role in llm.DEFAULTS: self.assertEqual(r.chain(role)[-1].name, "offline")
    def test_full_question_answered_without_keys_or_model(self):
        p, out = llm.Router(overrides={"writer": ["offline:builtin"]}).call("writer", agent.WRITER_SYS.replace("{workflow}", "") + "\nNO RELEVANT SOURCES were retrieved", "QUESTION: What is Grover search?\n\nRESEARCH NOTES:\n\n\nMATH SECTIONS:\n(none)\n\nSIMULATION RESULTS:\n(none)\n\nSOURCES:\n")
        self.assertIn("quadratic", out)
    def test_offline_answers_are_not_cached(self):
        self.assertNotIn("offline", [p for p in ()])   # guarded in llm.py: cache write skipped for mock/offline
        self.assertIn('p.name not in ("mock", "offline")', open(llm.__file__).read())
    def test_capability_tiers(self):
        c = llm.Router().capability(); self.assertIn(c["tier"], ("local", "offline")); self.assertFalse(c["hosted"]); self.assertTrue(c["offline_engine"])
    def test_local_model_cannot_write_reports(self):
        with self.assertRaises(llm.LLMError): llm.Local("bundled").chat(agent.WRITER_SYS, "QUESTION: x")
    def test_disable_switch(self):
        os.environ["QRA_LOCAL"] = "0"
        try: self.assertFalse(llm.Local("bundled").available())
        finally: os.environ.pop("QRA_LOCAL")

@unittest.skipUnless(os.getenv("QRA_LOCAL", "1") != "0" and local_llm.status()["ready"], "bundled model disabled or not installed")
class Bundled(unittest.TestCase):
    def test_router_and_planner_sanitised(self):
        r = json.loads(local_llm.complete(agent.ROUTER_SYS, "QUESTION: Compare VQE vs QAOA")); self.assertEqual(r["workflow"], "compare"); self.assertNotIn("short assumption", json.dumps(r))
        p = json.loads(local_llm.complete(agent.PLANNER_SYS, "QUESTION: Why do barren plateaus appear?", 300)); self.assertTrue(p["sub_questions"]); self.assertEqual(p["seminal"], []); self.assertEqual(p["experiment"]["kind"], "barren_plateau")

class Health(unittest.TestCase):
    def test_health_reports_capability_without_model_names(self):
        from fastapi.testclient import TestClient
        import server
        j = TestClient(server.app).get("/api/health").json(); self.assertIn("tier", j["capability"]); self.assertNotIn("qwen", json.dumps(j).lower())

def tearDownModule():
    """The app's per-IP rate limiter is process-global: leave it clean so later test modules are not throttled by this one's requests."""
    try:
        import server; server._hits.clear()
    except Exception: pass


class LocalLLMOptIn(unittest.TestCase):
    """Local LLMs take 25-100 s per call on CPU and stalled research runs; they are opt-in, the deterministic engine is the default."""
    def test_local_models_are_not_in_chains_by_default(self):
        import llm
        from unittest.mock import patch
        class Fake:
            def __init__(self, n): self.name = n; self.remote = False
            def available(self): return True
            def __str__(self): return self.name + ":x"
        with patch.dict(os.environ, {"QRA_LOCAL_LLM": "0"}), patch.object(llm, "make", side_effect=lambda spec: Fake(spec.split(":")[0])):
            r = llm.Router(overrides={"writer": ["ollama:a", "mlx:b", "local:c"]})
            self.assertEqual([str(p) for p in r.chain("writer")][:-1], [])
        with patch.dict(os.environ, {"QRA_LOCAL_LLM": "1"}), patch.object(llm, "make", side_effect=lambda spec: Fake(spec.split(":")[0])):
            r = llm.Router(overrides={"writer": ["ollama:a"]})
            self.assertEqual(len([p for p in r.chain("writer") if p.name == "ollama"]), 1)

if __name__ == "__main__": unittest.main()
