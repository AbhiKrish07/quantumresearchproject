"""Deterministic routing and validation at the model-to-execution boundary."""
import re
import experiments


def route(question, requested_mode=None):
    q = question.lower()
    if re.search(r"\b(compare|versus|vs\.?(?=\s)|difference between)\b", q):
        workflow, reason = "compare", "Comparison language detected"
    elif re.search(r"\b(survey|review|literature|state of the art|overview)\b", q):
        workflow, reason = "lit", "Literature review language detected"
    else:
        workflow, reason = "explain", "Focused explanation by default"
    automatic = "deep" if workflow != "explain" or len(question) > 220 else "fast"
    explicit = requested_mode in ("fast", "shallow", "deep")
    return dict(mode=requested_mode if explicit else automatic, workflow=workflow,
                reason=reason, mode_reason="User selected mode" if explicit else
                ("Multi-part or long request" if automatic == "deep" else "Short focused request"))


def _strings(value, limit, max_length=240):
    if not isinstance(value, list):
        return []
    out, seen = [], set()
    for item in value:
        if not isinstance(item, str):
            continue
        item = " ".join(item.split())
        key = item.casefold()
        if not 3 <= len(item) <= max_length or key in seen:
            continue
        out.append(item); seen.add(key)
        if len(out) >= limit:
            break
    return out


def validate_plan(raw, question, config):
    """Only bounded, known tasks may reach agents. Keep a visible fallback reason."""
    warnings = []
    if not isinstance(raw, dict):
        raw = {}
        warnings.append("Planner output was not an object")
    questions = _strings(raw.get("sub_questions"), config["subq"])
    if not questions:
        questions = [question]
        warnings.append("Using the original question because no valid sub-questions were returned")
    concepts = _strings(raw.get("math_concepts"), config["concepts"])
    seminal = _strings(raw.get("seminal"), 2, 160)
    spec = raw.get("experiment")
    experiment = None
    if spec is not None:
        try:
            if not isinstance(spec, dict) or not isinstance(spec.get("kind"), str):
                raise ValueError("invalid experiment")
            params = spec.get("params", {})
            if not isinstance(params, dict):
                raise ValueError("invalid experiment parameters")
            kind = spec["kind"]
            if kind not in experiments.CATALOG or set(params) - set(experiments.CATALOG[kind]["params"]):
                raise ValueError("unknown experiment or parameter")
            defaults = experiments.CATALOG[kind]["params"]
            for key, value in params.items():
                default = defaults[key]
                if isinstance(default, (list, tuple)) and not isinstance(value, (list, tuple)):
                    raise ValueError("expected a sweep")
                if not isinstance(default, (list, tuple)) and isinstance(value, (list, tuple, dict)):
                    raise ValueError("expected a scalar")
            params = experiments.validate(kind, params)
            experiment = dict(kind=kind, params=params,
                              why=(_strings([spec.get("why")], 1) or [question])[0])
        except (ValueError, TypeError, KeyError, OverflowError):
            warnings.append("Rejected an unsupported or out-of-budget experiment")
    return dict(sub_questions=questions, math_concepts=concepts, seminal=seminal,
                experiment=experiment, warnings=warnings)
