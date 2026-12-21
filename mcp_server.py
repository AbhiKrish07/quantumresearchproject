"""Model Context Protocol server for Qubit Research: lets Claude Desktop, Cursor, VS Code or any MCP client call the QKD physics core,
the circuit simulator, the classical-baseline check, citation tools and the research agent.
Implements MCP (JSON-RPC 2.0) directly, so it has no SDK dependency and runs on the app's Python.
Transports: stdio (`python mcp_server.py`, for local clients) and Streamable HTTP at POST /mcp (mounted by server.py; needs QRA_MCP_TOKEN).
Tool errors are returned as results with isError=true, never as protocol crashes; inputs are validated and bounded."""
from __future__ import annotations
import json, os, sys, math
from typing import Any, Callable

SUPPORTED = ("2025-06-18", "2025-03-26", "2024-11-05")
SERVER = {"name": "qubit-research", "version": "1.0.0"}
MAX_TEXT = 60_000
class ToolError(Exception): pass

def _shrink(o, depth=0):
    """Keep scalars and short lists; long arrays (per-qubit traces) become a count, so a tool answer stays readable by a model."""
    import numpy as np
    if isinstance(o, np.generic): return o.item()
    if isinstance(o, np.ndarray): o = o.tolist()
    if isinstance(o, dict): return {str(k): _shrink(v, depth + 1) for k, v in o.items()}
    if isinstance(o, (list, tuple)): return [_shrink(x, depth + 1) for x in o] if len(o) <= 24 else f"[{len(o)} items omitted]"
    return o if isinstance(o, (str, int, float, bool)) or o is None else str(o)
def _clip(obj) -> str:
    t = obj if isinstance(obj, str) else json.dumps(_shrink(obj), indent=1, default=str)
    return t if len(t) <= MAX_TEXT else t[:MAX_TEXT] + f"\n... [truncated {len(t) - MAX_TEXT} characters]"
def _num(a, k, default, lo, hi, integer=False):
    v = a.get(k, default)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v): raise ToolError(f"{k} must be a finite number")
    if integer and not float(v).is_integer(): raise ToolError(f"{k} must be an integer")
    if not lo <= v <= hi: raise ToolError(f"{k} must be between {lo} and {hi}")
    return int(v) if integer else float(v)
def _circuit(a):
    import sim
    c = a.get("circuit")
    if c is None and a.get("code"):
        import circuit_import; c = circuit_import.import_circuit(a["code"], a.get("framework", "auto"))["circuit"]
    errs = sim.validate(c) if c is not None else ["give `circuit` ({n, gates}) or `code` (OpenQASM 2 / PennyLane / Cirq)"]
    if errs: raise ToolError("; ".join(errs[:4]))
    return c

# ------------------------------------------------------------------ tools
def t_qkd_simulate(a):
    import communication as C
    p = a.get("protocol", "bb84"); kw = dict(transmissions=_num(a, "transmissions", 2048, 8, 20000, True), channel_error=_num(a, "channel_error", 0, 0, 1), eve_probability=_num(a, "eve_probability", 0, 0, 1), seed=_num(a, "seed", 7, 0, 2**31 - 1, True))
    fn = {"bb84": C.run_bb84, "b92": C.run_b92, "e91": C.run_e91}.get(p)
    if not fn: raise ToolError("protocol must be bb84, b92 or e91")
    return fn(**kw)
def t_qkd_theory(a):
    import qkd_theory as T
    if "observed_qber" in a:
        return T.check_against_theory(_num(a, "observed_qber", 0, 0, 1), _num(a, "n_tested", 1, 1, 10**9, True), _num(a, "noise", 0, 0, 1), _num(a, "eve", 0, 0, 1), a.get("model", "depolarizing"))
    return T.rate_vs_distance(_num(a, "max_km", 200, 10, 1000), _num(a, "step_km", 10, 1, 500))
def t_qkd_analyse_log(a):
    import qkd_export
    if not isinstance(a.get("csv"), str): raise ToolError("csv (text) is required")
    return qkd_export.analyse_log(a["csv"], pulses_sent=_num(a, "pulses_sent", 0, 0, 10**15, True), duration_s=_num(a, "duration_s", 0, 0, 10**9))
def t_circuit_simulate(a):
    import sim, numpy as np, mps
    c = _circuit(a); shots = _num(a, "shots", 1024, 1, 20000, True); p = np.abs(sim.statevector(c)) ** 2
    top = sorted(((format(i, f"0{c['n']}b"), float(x)) for i, x in enumerate(p) if x > 1e-9), key=lambda t: -t[1])[:16]
    return dict(n=c["n"], gates=len(c["gates"]), top_probabilities=dict(top), counts=sim.run_shots(c, shots, seed=_num(a, "seed", 1, 0, 2**31 - 1, True)), classical_baseline=mps.baseline_verdict(c), note="qubit 0 is the leftmost bit")
def t_classical_baseline(a):
    import mps; return mps.baseline_verdict(_circuit(a))
def t_circuit_import(a):
    import circuit_import
    if not isinstance(a.get("code"), str): raise ToolError("code (text) is required")
    return circuit_import.import_circuit(a["code"], a.get("framework", "auto"))
def t_citations_export(a):
    import citations
    if not isinstance(a.get("sources"), list) or not a["sources"]: raise ToolError("sources (non-empty list) is required")
    return citations.export(a["sources"][:300], a.get("format", "bibtex"))[0]
def t_citations_verify(a):
    import citations
    if not isinstance(a.get("sources"), list) or not a["sources"]: raise ToolError("sources (non-empty list) is required")
    return citations.verify(a["sources"], limit=15)
def t_noise_profile(a):
    import noise_import; return noise_import.parse(a.get("calibration"))
def t_research_ask(a):
    import integrations, agent, llm
    q = a.get("question")
    if not isinstance(q, str) or len(q.strip()) < 4: raise ToolError("question (text) is required")
    r = integrations.ask(q, llm.Router(), agent.run, owner="mcp")
    return dict(answer=r["text"], references=r.get("references", []), report=r.get("answer", ""), ok=r["ok"])

def _schema(props: dict, required=()) -> dict: return {"type": "object", "properties": props, "required": list(required), "additionalProperties": False}
_CIRC = {"circuit": {"type": "object", "description": "{n: qubits (1-8), gates: [{g, q:[...], theta?}]}"}, "code": {"type": "string", "description": "OpenQASM 2 / PennyLane / Cirq source (parsed, never executed)"}, "framework": {"type": "string", "enum": ["auto", "openqasm2", "pennylane", "cirq"]}}
TOOLS: dict[str, tuple[str, dict, Callable, bool]] = {
 "qkd_simulate": ("Run a software simulation of BB84, B92 or E91 quantum key distribution with optional channel noise and an intercept-resend eavesdropper. Returns QBER, sifted/final key sizes and security decision.",
    _schema({"protocol": {"type": "string", "enum": ["bb84", "b92", "e91"]}, "transmissions": {"type": "integer"}, "channel_error": {"type": "number"}, "eve_probability": {"type": "number"}, "seed": {"type": "integer"}}), t_qkd_simulate, True),
 "qkd_theory": ("Analytic QKD reference: key rate versus distance against the PLOB bound, or check an observed QBER against the theoretical value for given noise and eavesdropping.",
    _schema({"max_km": {"type": "number"}, "step_km": {"type": "number"}, "observed_qber": {"type": "number"}, "n_tested": {"type": "integer"}, "noise": {"type": "number"}, "eve": {"type": "number"}, "model": {"type": "string", "enum": ["depolarizing", "bitflip", "dephasing"]}}), t_qkd_theory, True),
 "qkd_analyse_log": ("Estimate QBER, abort decision and finite-key secret length from a measured key-exchange CSV (alice_bit,bob_bit[,alice_basis,bob_basis,click]).",
    _schema({"csv": {"type": "string"}, "pulses_sent": {"type": "integer"}, "duration_s": {"type": "number"}}, ["csv"]), t_qkd_analyse_log, True),
 "circuit_simulate": ("Exactly simulate a circuit of up to 8 qubits and return probabilities, sampled counts and the classical (matrix-product-state) baseline verdict.", _schema({**_CIRC, "shots": {"type": "integer"}, "seed": {"type": "integer"}}), t_circuit_simulate, True),
 "classical_baseline": ("Check whether a cheap classical tensor-network simulation reproduces a circuit, i.e. whether a quantum run would add anything.", _schema(_CIRC), t_classical_baseline, True),
 "circuit_import": ("Convert OpenQASM 2, PennyLane or Cirq code into the simulator's circuit format.", _schema({"code": {"type": "string"}, "framework": {"type": "string"}}, ["code"]), t_circuit_import, True),
 "citations_export": ("Export source records as BibTeX, RIS or CSL-JSON.", _schema({"sources": {"type": "array", "items": {"type": "object"}}, "format": {"type": "string", "enum": ["bibtex", "ris", "csl-json"]}}, ["sources"]), t_citations_export, True),
 "citations_verify": ("Verify references against Crossref, OpenAlex and Semantic Scholar; flags retractions and unfindable papers.", _schema({"sources": {"type": "array", "items": {"type": "object"}}}, ["sources"]), t_citations_verify, True),
 "noise_profile_from_calibration": ("Convert IBM or IQM calibration data into an emulator noise profile.", _schema({"calibration": {"type": "object"}}, ["calibration"]), t_noise_profile, True),
 "research_ask": ("Ask the research agent a quantum-computing question and get a cited answer (uses local/offline engines unless the server owner allows hosted models).", _schema({"question": {"type": "string"}}, ["question"]), t_research_ask, False),
}

# ------------------------------------------------------------------ protocol
def _err(i, code, msg): return {"jsonrpc": "2.0", "id": i, "error": {"code": code, "message": msg}}
def handle(msg: Any) -> dict | None:
    """One JSON-RPC message in, one response out (None for notifications)."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str): return _err(msg.get("id") if isinstance(msg, dict) else None, -32600, "invalid request")
    m, i, params = msg["method"], msg.get("id"), msg.get("params") or {}
    if "id" not in msg: return None                                   # notification (initialized, cancelled, ...)
    if not isinstance(params, dict): return _err(i, -32602, "params must be an object")
    if m == "initialize":
        v = params.get("protocolVersion"); v = v if v in SUPPORTED else SUPPORTED[0]
        return {"jsonrpc": "2.0", "id": i, "result": {"protocolVersion": v, "capabilities": {"tools": {"listChanged": False}}, "serverInfo": SERVER,
                "instructions": "Quantum research tools: QKD simulation and theory, circuit simulation with a classical baseline, citation tools, and a cited research agent. All simulations are software; none claims hardware results."}}
    if m == "ping": return {"jsonrpc": "2.0", "id": i, "result": {}}
    if m == "tools/list":
        return {"jsonrpc": "2.0", "id": i, "result": {"tools": [{"name": n, "description": d, "inputSchema": s, "annotations": {"readOnlyHint": True, "idempotentHint": idem, "openWorldHint": n in ("citations_verify", "research_ask")}} for n, (d, s, _, idem) in TOOLS.items()]}}
    if m == "tools/call":
        name, args = params.get("name"), params.get("arguments") or {}
        if not isinstance(name, str) or name not in TOOLS: return _err(i, -32602, "unknown tool")
        if not isinstance(args, dict): return _err(i, -32602, "arguments must be an object")
        extra = set(args) - set(TOOLS[name][1]["properties"])
        try:
            if extra: raise ToolError("unknown argument(s): " + ", ".join(sorted(extra)))
            out = TOOLS[name][2](args); return {"jsonrpc": "2.0", "id": i, "result": {"content": [{"type": "text", "text": _clip(out)}], "isError": False}}
        except (ToolError, ValueError, PermissionError) as e: text = str(e)[:500]
        except Exception as e: text = f"{type(e).__name__}: tool failed"
        return {"jsonrpc": "2.0", "id": i, "result": {"content": [{"type": "text", "text": text}], "isError": True}}
    return _err(i, -32601, f"method not found: {m}")

def handle_payload(body: bytes) -> tuple[int, Any]:
    """HTTP helper: (status, json-able). Supports batches; a body of only notifications gets 202."""
    try: data = json.loads(body.decode("utf-8"))
    except Exception: return 400, _err(None, -32700, "parse error")
    if isinstance(data, list):
        if not data or len(data) > 20: return 400, _err(None, -32600, "batch must contain 1-20 messages")
        out = [r for r in (handle(x) for x in data) if r is not None]; return (202, None) if not out else (200, out)
    r = handle(data); return (202, None) if r is None else (200, r)

def serve_stdio(inp=None, out=None):
    inp, out = inp or sys.stdin, out or sys.stdout
    for line in inp:
        if not line.strip(): continue
        status, resp = handle_payload(line.encode("utf-8"))
        if resp is not None: out.write(json.dumps(resp) + "\n"); out.flush()

if __name__ == "__main__": serve_stdio()
