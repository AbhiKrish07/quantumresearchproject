import agent
import planning
import pytest


@pytest.mark.parametrize("question,mode,workflow", [
    ("Explain the Bell state", "fast", "explain"),
    ("Compare VQE and QAOA", "deep", "compare"),
    ("Survey quantum error correction", "deep", "lit"),
    ("What is a Pauli operator?", "fast", "explain"),
    ("Review the literature on Grover", "deep", "lit"),
])
def test_routes(question, mode, workflow):
    result = planning.route(question)
    assert (result["mode"], result["workflow"]) == (mode, workflow)
    assert result["reason"] and result["mode_reason"]


def test_explicit_mode():
    assert planning.route("Compare two algorithms", "fast")["mode"] == "fast"


def test_plan_bounded_and_deduplicated():
    plan = planning.validate_plan({
        "sub_questions": [" What is fidelity? ", "what is fidelity?", 4, "How does noise affect it?", "Extra?"],
        "math_concepts": ["Density matrix", "Density matrix"],
        "seminal": "invented string",
        "experiment": {"kind": "vqe", "params": {"steps": 9999}},
    }, "Explain fidelity", agent.MODES["fast"])
    assert plan["sub_questions"] == ["What is fidelity?", "How does noise affect it?"]
    assert plan["math_concepts"] == ["Density matrix"]
    assert plan["seminal"] == [] and plan["experiment"] is None
    assert plan["warnings"]


@pytest.mark.parametrize("spec", [
    {"kind": []}, {"kind": "unknown"}, {"kind": "vqe", "params": {"n": [2, 8]}},
    {"kind": "mps_baseline", "params": {"qubits": 100}},
    {"kind": "trainability_depth", "params": {"depths": [999]}},
    {"kind": "vqe", "params": {"shell": "anything"}},
])
def test_reject_invalid_experiments(spec):
    plan = planning.validate_plan({"experiment": spec}, "Explain VQE", agent.MODES["fast"])
    assert plan["experiment"] is None


def test_valid_experiment_and_fallback():
    plan = planning.validate_plan({"experiment": {"kind": "grover_curve", "params": {"n": 3, "marked": "101"}}},
                                  "Explain Grover", agent.MODES["fast"])
    assert plan["experiment"]["kind"] == "grover_curve"
    assert plan["sub_questions"] == ["Explain Grover"]


def test_planner_and_prefetch_failure_are_independent():
    class BrokenRouter:
        def call(self, *args, **kwargs):
            raise OSError("planner unavailable")
    def broken_search(*args):
        raise OSError("search unavailable")
    events = []
    agent.orchestrate("Explain a Bell state", BrokenRouter(), lambda **e: events.append(e), broken_search, "fast")
    assert any(e.get("step") == "fallback" for e in events)
    assert any(e.get("step") == "prefetch_warning" for e in events)
    assert any(e.get("step") == "plan" and e["sub_questions"] == ["Explain a Bell state"] for e in events)
    assert events[-1]["step"] == "final" and events[-1]["verified"] is False


@pytest.mark.parametrize("verdict,citation", [
    ("not JSON", "[1]"),
    ('{"supported":true,"issues":[]}', "[99]"),
    ('{"supported":true,"issues":["Claim is unsupported"]}', "[1]"),
])
def test_invalid_verification_never_marks_report_supported(verdict, citation):
    import json
    from types import SimpleNamespace
    from pathlib import Path
    source = json.loads((Path(__file__).resolve().parents[1] / "fixtures.json").read_text())[0]
    provider = SimpleNamespace(family="fixture")
    answer = ("A Bell state is a maximally entangled two-qubit state " + citation + ". ") * 35

    class FixtureRouter:
        def call(self, role, *args, **kwargs):
            if role == "planner":
                return provider, json.dumps({"sub_questions": ["What is a Bell state?"], "math_concepts": []})
            if role == "researcher":
                return provider, json.dumps({"notes": [{"source": 1, "claim": "The gradient can vanish",
                    "quote": "the gradient is on average zero"}], "follow_up_query": None})
            if role == "verifier":
                return provider, verdict
            return provider, answer

        def stream(self, *args, **kwargs):
            yield provider, answer

    events = []
    agent.orchestrate("Explain Bell states", FixtureRouter(), lambda **e: events.append(e),
                      lambda queries: ([source], []), "fast")
    assert events[-1]["step"] == "final"
    assert events[-1]["verified"] is False
