"""Matrix-product-state baseline: exactness, truncation behaviour, and the gatekeeper verdict."""
import random, unittest, numpy as np
import mps, sim, algorithms as A, experiments

def _random_circuit(rng, n, depth=40):
    gates = []
    for _ in range(depth):
        k = rng.choice(["h", "t", "s", "rx", "ry", "rz", "cx", "cz", "swap", "cp"])
        if k in ("cx", "cz", "swap", "cp"): a, b = rng.sample(range(n), 2); g = {"g": k, "q": [a, b]}
        else: g = {"g": k, "q": [rng.randrange(n)]}
        if k in ("rx", "ry", "rz", "cp"): g["theta"] = rng.uniform(0, 6.28)
        gates.append(g)
    return {"n": n, "gates": gates}

class MPSTests(unittest.TestCase):
    def test_exact_when_chi_is_large(self):
        rng = random.Random(3)
        for _ in range(25):                                   # includes non-adjacent and reversed-order two-qubit gates
            c = _random_circuit(rng, rng.randint(2, 8)); m = mps.MPS(c["n"], 64).run(c)
            self.assertGreater(abs(np.vdot(sim.statevector(c), m.to_vector())) ** 2, 1 - 1e-9)
            self.assertLess(m.discarded, 1e-18)
    def test_truncation_lowers_fidelity_and_is_reported(self):
        c = A.vqc(12, 8, np.random.default_rng(1).uniform(0, 6.28, 2 * 12 * 8)); lo = mps.classical_check(c, 2); hi = mps.classical_check(c, 32)
        self.assertLess(lo["fidelity"], .5); self.assertGreater(lo["discarded_weight"], .1); self.assertGreater(hi["fidelity"], .999)
        self.assertFalse(lo["classical_reproduces"]); self.assertTrue(hi["classical_reproduces"])
    def test_ghz_at_forty_qubits_is_cheap_for_mps(self):
        c = {"n": 40, "gates": [{"g": "h", "q": [0]}] + [{"g": "cx", "q": [i, i + 1]} for i in range(39)]}; r = mps.classical_check(c, 4)
        self.assertTrue(r["classical_reproduces"]); self.assertEqual(r["max_bond_used"], 2); self.assertLess(r["mps_bytes"], 10_000); self.assertGreater(r["statevector_bytes"], 10 ** 13)
    def test_rejects_three_qubit_gates(self):
        with self.assertRaises(ValueError): mps.MPS(3).run({"n": 3, "gates": [{"g": "ccx", "q": [0, 1, 2]}]})
    def test_experiment_is_deterministic_and_validated(self):
        a = experiments.run("mps_baseline"); b = experiments.run("mps_baseline")
        self.assertEqual(a["series"], b["series"]); self.assertEqual(a["seed"], 7)
        self.assertTrue(all(0 <= y <= 1 + 1e-9 for s in a["series"] for y in s["y"]))
        self.assertTrue(all(s["y"][0] > .99 for s in a["series"][1:]))          # depth 1 is nearly a product state
        with self.assertRaises(ValueError): experiments.run("mps_baseline", {"qubits": 30})
    def test_baseline_verdict_levels(self):
        prod = mps.baseline_verdict({"n": 4, "gates": [{"g": "h", "q": [i]} for i in range(4)]}); self.assertEqual(prod["bond_dimension_needed"], 1)
        ghz = mps.baseline_verdict({"n": 6, "gates": [{"g": "h", "q": [0]}] + [{"g": "cx", "q": [i, i + 1]} for i in range(5)]}); self.assertEqual(ghz["bond_dimension_needed"], 2); self.assertIn("Low entanglement", ghz["reading"])
        deep = mps.baseline_verdict(A.vqc(6, 6, np.random.default_rng(2).uniform(0, 6.28, 72))); self.assertGreater(deep["bond_dimension_needed"], 2)
        self.assertEqual(deep["curve"][-1]["fidelity"], 1.0); self.assertIn("necessary condition", deep["caveat"])
        self.assertFalse(mps.baseline_verdict({"n": 3, "gates": [{"g": "ccx", "q": [0, 1, 2]}]})["available"])
    def test_simulate_endpoint_returns_baseline(self):
        from fastapi.testclient import TestClient
        import server
        r = TestClient(server.app).post("/api/simulate", json={"circuit": {"n": 3, "gates": [{"g": "h", "q": [0]}, {"g": "cx", "q": [0, 1]}]}}).json()
        self.assertTrue(r["baseline"]["available"]); self.assertEqual(r["baseline"]["bond_dimension_needed"], 2)
if __name__ == "__main__": unittest.main()
