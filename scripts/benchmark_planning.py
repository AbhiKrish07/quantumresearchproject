"""Reproducible local router and plan-validator benchmark. No model or network calls."""
import argparse
import json
import os
import platform
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import planning

ROUTES = [
    ("Explain Bell states", "fast", "explain"),
    ("What is a qubit?", "fast", "explain"),
    ("Derive the parameter-shift rule", "fast", "explain"),
    ("How does teleportation work?", "fast", "explain"),
    ("Explain Grover search", "fast", "explain"),
    ("What causes decoherence?", "fast", "explain"),
    ("Derive the density matrix", "fast", "explain"),
    ("Explain local cost functions", "fast", "explain"),
    ("What is a Hamiltonian?", "fast", "explain"),
    ("Explain quantum fidelity", "fast", "explain"),
    ("Compare VQE and QAOA", "deep", "compare"),
    ("Compare local and global costs", "deep", "compare"),
    ("Grover versus classical search", "deep", "compare"),
    ("Difference between mixed and pure states", "deep", "compare"),
    ("Compare error correction codes", "deep", "compare"),
    ("Survey quantum error correction", "deep", "lit"),
    ("Review the literature on barren plateaus", "deep", "lit"),
    ("Give an overview of quantum algorithms", "deep", "lit"),
    ("State of the art in quantum simulation", "deep", "lit"),
    ("Literature on quantum control", "deep", "lit"),
]
CONFIG = {"subq": 2, "concepts": 1}
PLANS = [
    ({"sub_questions": ["What is fidelity?", "What is fidelity?"]}, 1, False),
    ({"sub_questions": "bad"}, 1, False),
    (None, 1, False),
    ({"math_concepts": [None, "Density matrices", "Density matrices"]}, 1, False),
    ({"experiment": {"kind": "grover_curve", "params": {"n": 3}}}, 1, True),
    ({"experiment": {"kind": "vqe", "params": {"steps": 99999}}}, 1, False),
    ({"experiment": {"kind": "unknown"}}, 1, False),
    ({"experiment": {"kind": []}}, 1, False),
    ({"experiment": {"kind": "mps_baseline", "params": {"qubits": 99}}}, 1, False),
    ({"experiment": {"kind": "trainability_depth", "params": {"depths": [100]}}}, 1, False),
    ({"experiment": {"kind": "vqe", "params": {"n": [2, 8]}}}, 1, False),
    ({"experiment": {"kind": "vqe", "params": {"unknown": 1}}}, 1, False),
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output")
    args = parser.parse_args()
    elapsed, failures = [], []
    for question, mode, workflow in ROUTES:
        start = time.perf_counter()
        result = planning.route(question)
        elapsed.append((time.perf_counter() - start) * 1e6)
        if (result["mode"], result["workflow"]) != (mode, workflow):
            failures.append("route: " + question)
    for i, (raw, minimum_questions, experiment) in enumerate(PLANS):
        plan = planning.validate_plan(raw, "Explain fidelity", CONFIG)
        if not minimum_questions <= len(plan["sub_questions"]) <= CONFIG["subq"] or bool(plan["experiment"]) != experiment:
            failures.append("plan: " + str(i))
    report = dict(scope="Synthetic deterministic routing and schema validation only",
                  python=platform.python_version(), route_cases=len(ROUTES), plan_cases=len(PLANS),
                  passed=len(ROUTES) + len(PLANS) - len(failures), failures=failures,
                  route_median_microseconds=round(statistics.median(elapsed), 2),
                  limitations=["No live model quality, external retrieval, or hardware validation"])
    output = json.dumps(report, indent=2)
    print(output)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as f: f.write(output + "\n")
    return bool(failures)


if __name__ == "__main__": sys.exit(main())
