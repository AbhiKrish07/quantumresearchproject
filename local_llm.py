"""Bundled local model: a small open-weight instruct model (GGUF, 4-bit) run in-process with llama.cpp. No network, no key.
Used for short structured roles (router, planner, takeaway, verifier, experiment mapping) where the output is constrained by a JSON schema;
long-form writing stays with the grounded offline engine unless QRA_LOCAL_WRITER=1, because a ~1.5B model on a CPU writes worse than extractive,
cited text. Weights are fetched at build time by scripts/fetch_model.py (pinned URL + SHA-256) or placed manually in models/."""
from __future__ import annotations
import os, glob, json, threading

HERE = os.path.dirname(os.path.abspath(__file__))
_lock = threading.Lock(); _llm = {"m": None, "path": None, "err": None}

SCHEMAS = {
 "ROUTER of a quantum": {"type": "object", "properties": {"mode": {"enum": ["shallow", "deep"]}, "workflow": {"enum": ["explain", "lit", "compare"]},
                          "assumptions": {"type": "array", "items": {"type": "string"}, "maxItems": 2}}, "required": ["mode", "workflow", "assumptions"]},
 "PLANNER of a quantum": {"type": "object", "properties": {"sub_questions": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 4},
                          "queries": {"type": "array", "items": {"type": "string"}, "maxItems": 0}, "seminal": {"type": "array", "items": {"type": "string"}, "maxItems": 2},
                          "math_concepts": {"type": "array", "items": {"type": "string"}, "maxItems": 3}}, "required": ["sub_questions", "queries", "seminal", "math_concepts"]},
 "strict VERIFIER": {"type": "object", "properties": {"supported": {"type": "boolean"}, "issues": {"type": "array", "items": {"type": "string"}, "maxItems": 5}}, "required": ["supported", "issues"]},
 "friendly, precise quantum research assistant": {"type": "object", "properties": {"takeaway": {"type": "string"}, "suggestions": {"type": "array", "items": {"type": "string"}, "minItems": 3, "maxItems": 3}}, "required": ["takeaway", "suggestions"]},
}
# Measured: the 1.5B model is reliable for routing/planning under a JSON schema, but invents facts in free summaries (takeaway) and cannot check citations (verifier).
# Those two stay with the deterministic offline engine, which is exact and instant.
ROLES_USING_LOCAL = ("ROUTER of a quantum", "PLANNER of a quantum")

def model_path():
    p = os.getenv("QRA_LOCAL_MODEL", "").strip()
    if p and os.path.exists(p): return p
    f = sorted(glob.glob(os.path.join(HERE, "models", "*.gguf")))
    return f[0] if f else None

def runtime_ok():
    try: import llama_cpp  # noqa: F401
    except Exception: return False
    return True

def status():
    p = model_path(); return dict(runtime=runtime_ok(), model_file=bool(p), ready=bool(p) and runtime_ok(), size_mb=round(os.path.getsize(p) / 1e6) if p else 0, error=_llm["err"], loaded=_llm["m"] is not None)

def _load():
    with _lock:
        if _llm["m"] is not None: return _llm["m"]
        p = model_path()
        if not p: raise RuntimeError("no GGUF model file found in models/ (run scripts/fetch_model.py)")
        from llama_cpp import Llama      # threads are capped at 4: spin-waiting beyond the physical cores slows llama.cpp badly on a shared host
        try: _llm["m"] = Llama(model_path=p, n_ctx=int(os.getenv("QRA_LOCAL_CTX", "4096")), n_threads=int(os.getenv("QRA_LOCAL_THREADS", str(min(4, max(2, (os.cpu_count() or 4) // 2))))), verbose=False)
        except Exception as e: _llm["err"] = str(e)[:200]; raise
        _llm["path"] = p; return _llm["m"]

def complete(system, user, max_tokens=500, temperature=0.0):
    schema = next((v for k, v in SCHEMAS.items() if k in system), None); m = _load(); budget = max(512, int(os.getenv("QRA_LOCAL_CTX", "4096")) - max_tokens - 256) * 3
    kw = dict(messages=[{"role": "system", "content": system[:budget // 2]}, {"role": "user", "content": user[:budget // 2]}], max_tokens=max_tokens, temperature=temperature)
    if schema: kw["response_format"] = {"type": "json_object", "schema": schema}
    with _lock:                                   # one generation at a time: a single CPU model must not be shared across threads
        r = m.create_chat_completion(**kw)
    return _clean(system, user, r["choices"][0]["message"]["content"])

PLACEHOLDERS = ("short assumption", "exact title of", "formal concepts that need")
def _clean(system, user, text):
    """A 1.5B model sometimes echoes schema placeholders or leaves empty strings; code, not the model, has the last word on structure."""
    if not any(k in system for k in SCHEMAS): return text
    try: j = json.loads(text)
    except Exception: return text
    scrub = lambda xs: [x.strip() for x in xs if isinstance(x, str) and x.strip() and not any(p in x.lower() for p in PLACEHOLDERS)]
    import offline
    if "ROUTER of a quantum" in system:
        rule = json.loads(offline.ENGINE.router(user)); j["assumptions"] = scrub(j.get("assumptions", []))
        if rule["workflow"] != "explain": j["workflow"] = rule["workflow"]          # explicit 'vs' / 'survey' wording beats a small model's guess
    elif "PLANNER of a quantum" in system:
        q = user.split("QUESTION:")[-1].strip()
        for k in ("sub_questions", "seminal", "math_concepts"): j[k] = scrub(j.get(k, []))
        j["sub_questions"] = j["sub_questions"] or [q[:240]]; j["queries"] = []; j["seminal"] = []     # a small model cannot know which papers exist
        j["math_concepts"] = j["math_concepts"] or [c["title"] for c in offline.match_cards(q, 1)]
        kind = offline.pick_experiment(q); j["experiment"] = {"kind": kind, "params": {}, "why": "a small simulation can test the claim numerically"} if kind else None
    elif "strict VERIFIER" in system: j["issues"] = scrub(j.get("issues", []))
    return json.dumps(j)
