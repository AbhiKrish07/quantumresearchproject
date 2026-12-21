"""Import circuits written for other frameworks into the simulator's {"n", "gates"} format. TEXT PARSERS ONLY: pasted code is never executed.
Supported: OpenQASM 2.0, PennyLane (qml.*), Cirq (cirq.*). Anything outside the simulator's gate set is rejected with the line and the reason."""
from __future__ import annotations
import re, ast, math
import sim

MAX_LEN = 200_000
_PI = re.compile(r"\b(?:np|numpy|math|cirq|sympy)\.pi\b|\bpi\b")

def angle(expr: str) -> float:
    s = _PI.sub("(3.141592653589793)", expr.strip())
    def ev(n):
        if isinstance(n, ast.Expression): return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool): return float(n.value)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)): v = ev(n.operand); return -v if isinstance(n.op, ast.USub) else v
        if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)):
            a, b = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Pow) and abs(b) > 8: raise ValueError("exponent too large")
            return {ast.Add: a + b, ast.Sub: a - b, ast.Mult: a * b, ast.Div: a / b if b else math.nan, ast.Pow: a ** b if not (a == 0 and b < 0) else math.nan}[type(n.op)]
        raise ValueError(f"unsupported angle expression '{expr}'")
    v = ev(ast.parse(s, mode="eval"))
    if not math.isfinite(v): raise ValueError(f"angle '{expr}' is not finite")
    return v

def _finish(n, gates, source):
    c = {"n": n, "gates": gates}; errs = sim.validate(c)
    if errs: raise ValueError("; ".join(errs[:4]))
    return dict(circuit=c, source=source, n=n, gate_count=len(gates))

def _gate(name, qs, theta=None):
    g = {"g": name, "q": list(qs)}
    if theta is not None: g["theta"] = theta
    return g

# ------------------------------------------------------------------ OpenQASM 2
QASM_1Q = {"h", "x", "y", "z", "s", "t", "sdg", "tdg", "id"}
QASM_ALIAS = {"u1": "rz", "p": "rz", "phase": "rz", "cu1": "cp", "cphase": "cp", "cnot": "cx"}   # u1/p equal rz up to a global phase (irrelevant to measurement statistics)
def from_qasm(text: str):
    if len(text) > MAX_LEN: raise ValueError("input too large")
    text = re.sub(r"//[^\n]*", "", text); regs, off, gates, n = {}, 0, [], 0
    for stmt in [s.strip() for s in text.split(";") if s.strip()]:
        low = stmt.lower()
        if low.startswith(("openqasm", "include", "creg", "barrier", "measure", "reset", "//")): continue
        m = re.fullmatch(r"qreg\s+(\w+)\s*\[\s*(\d+)\s*\]", stmt)
        if m: regs[m.group(1)] = (off, int(m.group(2))); off += int(m.group(2)); continue
        m = re.fullmatch(r"(\w+)\s*(?:\(([^)]*)\))?\s+(.+)", stmt, re.S)
        if not m: raise ValueError(f"cannot parse: {stmt[:60]}")
        name, arg, qtxt = m.group(1).lower(), m.group(2), m.group(3)
        name = QASM_ALIAS.get(name, name); qs = []
        for t in [x.strip() for x in qtxt.split(",")]:
            mm = re.fullmatch(r"(\w+)\s*\[\s*(\d+)\s*\]", t)
            if not mm or mm.group(1) not in regs: raise ValueError(f"unknown qubit '{t}'")
            r0, rn = regs[mm.group(1)]
            if int(mm.group(2)) >= rn: raise ValueError(f"qubit {t} out of range")
            qs.append(r0 + int(mm.group(2)))
        if name in ("rx", "ry", "rz", "cp"):
            if arg is None: raise ValueError(f"{name} needs an angle")
            gates.append(_gate(name, qs, angle(arg)))
        elif name in sim.ONE | sim.TWO | sim.THREE: gates.append(_gate(name, qs))
        else: raise ValueError(f"gate '{name}' is not supported by the simulator")
    return _finish(off, gates, "openqasm2")

# ------------------------------------------------------------------ PennyLane
PL = {"hadamard": "h", "paulix": "x", "pauliy": "y", "pauliz": "z", "s": "s", "t": "t", "identity": "id", "cnot": "cx", "cz": "cz", "swap": "swap", "toffoli": "ccx", "ccz": "ccz",
      "rx": "rx", "ry": "ry", "rz": "rz", "controlledphaseshift": "cp", "cphase": "cp", "phaseshift": "rz"}
def _wires(txt):
    m = re.search(r"wires\s*=\s*(\[[^\]]*\]|\d+)", txt)
    if m: ws = m.group(1)
    else:
        m = re.search(r"(\[[^\]]*\])\s*\)?\s*$", txt) or re.search(r",\s*(\d+)\s*\)?\s*$", txt); ws = m.group(1) if m else None
    if ws is None: raise ValueError("no wires given")
    return [int(x) for x in re.findall(r"\d+", ws)]
def from_pennylane(text: str):
    if len(text) > MAX_LEN: raise ValueError("input too large")
    gates, hi = [], -1
    text = re.sub(r"^\s*return\b.*$", "", text, flags=re.M)     # measurements/observables are not gates
    text = re.sub(r"qml\.(expval|var|probs|sample|counts|state)\([^\n]*", "", text)
    for ln in text.splitlines():
        for m in re.finditer(r"\bqml\.(\w+)\s*\(([^()]*(?:\[[^\]]*\][^()]*)*)\)", ln):
            op, args = m.group(1), m.group(2); k = op.lower()
            if k in ("device", "qnode", "expval", "probs", "state", "sample", "var", "counts", "draw", "draw_mpl", "adjoint", "ctrl"):
                if k in ("adjoint", "ctrl"): raise ValueError(f"qml.{op} is not supported")
                continue
            if k not in PL: raise ValueError(f"qml.{op} is not supported by the simulator")
            name = PL[k]; ws = _wires(args); hi = max(hi, *ws)
            if name in ("rx", "ry", "rz", "cp"): gates.append(_gate(name, ws, angle(args.split(",")[0].replace("phi=", "").replace("theta=", ""))))
            else: gates.append(_gate(name, ws))
    dev = re.search(r"wires\s*=\s*(\d+)", text) if "qml.device" in text else None
    n = max(hi + 1, int(dev.group(1)) if dev else 0)
    if n == 0: raise ValueError("no PennyLane gates found")
    return _finish(n, gates, "pennylane")

# ------------------------------------------------------------------ Cirq
CQ = {"h": "h", "x": "x", "y": "y", "z": "z", "s": "s", "t": "t", "i": "id", "cnot": "cx", "cx": "cx", "cz": "cz", "swap": "swap", "ccx": "ccx", "toffoli": "ccx", "ccz": "ccz", "cczpowgate": "ccz"}
def from_cirq(text: str):
    if len(text) > MAX_LEN: raise ValueError("input too large")
    names, nxt = {}, [0]
    def idx(tok):
        tok = tok.strip()
        m = re.fullmatch(r"cirq\.LineQubit\(\s*(\d+)\s*\)", tok)
        if m: return int(m.group(1))
        m = re.fullmatch(r"cirq\.GridQubit\(\s*0\s*,\s*(\d+)\s*\)|cirq\.GridQubit\(\s*(\d+)\s*,\s*0\s*\)", tok)
        if m: return int(m.group(1) or m.group(2))
        m = re.fullmatch(r"(\w+)\s*\[\s*(\d+)\s*\]", tok)
        if m and m.group(1) in names and isinstance(names[m.group(1)], tuple): return names[m.group(1)][0] + int(m.group(2))
        if tok in names and isinstance(names[tok], int): return names[tok]
        raise ValueError(f"unknown qubit '{tok}'")
    for m in re.finditer(r"^\s*([\w\s,]+?)\s*=\s*cirq\.(LineQubit|GridQubit)\.range\(\s*(?:(\d+)\s*,\s*)?(\d+)\s*\)", text, re.M):
        lo, hi = (int(m.group(3)), int(m.group(4))) if m.group(3) else (0, int(m.group(4))); vs = [v.strip() for v in m.group(1).split(",")]
        if len(vs) == 1: names[vs[0]] = (lo,)
        else:
            for i, v in enumerate(vs): names[v] = lo + i
    for m in re.finditer(r"^\s*(\w+)\s*=\s*(cirq\.LineQubit\(\s*\d+\s*\))", text, re.M): names[m.group(1)] = idx(m.group(2))
    gates, hi = [], -1
    text = re.sub(r"cirq\.(?:Circuit|Moment)\(", "(", text); text = re.sub(r"cirq\.measure(?:_each)?\([^()]*\)", "", text)   # wrappers and measurements are not gates
    op = re.compile(r"cirq\.(\w+)(?:\(\s*([^()]*?)\s*\))?\s*(?:\.on\(|\()\s*([^()]*(?:\([^()]*\)[^()]*)*)\)")
    for ln in text.splitlines():
        if ln.strip().startswith(("#", "import", "from")): continue
        for m in op.finditer(ln):
            name, targ, qtxt = m.group(1), m.group(2), m.group(3); k = name.lower()
            if k in ("linequbit", "gridqubit", "circuit", "simulator", "measure", "moment"): continue
            qs = [idx(t) for t in re.split(r",(?![^()]*\))", qtxt)]; hi = max(hi, *qs)
            if k in ("rx", "ry", "rz") and targ is not None:
                a = re.sub(r"^(rads|radians)\s*=\s*", "", targ.strip()); gates.append(_gate(k, qs, angle(a)))
            elif k in CQ: gates.append(_gate(CQ[k], qs))
            else: raise ValueError(f"cirq.{name} is not supported by the simulator")
    if not gates: raise ValueError("no Cirq gates found")
    return _finish(hi + 1, gates, "cirq")

def detect(text: str) -> str:
    t = text or ""
    if re.search(r"^\s*OPENQASM", t, re.M | re.I) or re.search(r"\bqreg\b", t): return "openqasm2"
    if "qml." in t or "pennylane" in t.lower(): return "pennylane"
    if "cirq." in t: return "cirq"
    raise ValueError("could not tell the framework: expected OpenQASM 2, PennyLane (qml.*) or Cirq (cirq.*)")

def import_circuit(text: str, framework: str = "auto"):
    fw = detect(text) if framework in ("auto", "", None) else framework.lower()
    fn = {"openqasm2": from_qasm, "qasm": from_qasm, "pennylane": from_pennylane, "cirq": from_cirq}.get(fw)
    if not fn: raise ValueError("framework must be auto, openqasm2, pennylane or cirq")
    return fn(text)
