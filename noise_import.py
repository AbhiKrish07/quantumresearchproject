"""Turn a real device's calibration data into an emulator noise profile (p1, p2, readout, T1, T2).
Accepts: IBM backend properties JSON (qiskit `backend.properties().to_dict()`), IQM-style observations, or a flat/nested JSON of the three error rates.
Medians are used, not means, so one bad qubit does not define the device; the profile says how many qubits/gates it came from."""
from __future__ import annotations
import statistics, math

TO_US = {"us": 1.0, "µs": 1.0, "ms": 1e3, "s": 1e6, "ns": 1e-3}
MAX_P = 0.5
def _med(xs): xs = [x for x in xs if isinstance(x, (int, float)) and math.isfinite(x)]; return statistics.median(xs) if xs else None

def from_ibm(props: dict) -> dict:
    one, two, ro, t1, t2 = [], [], [], [], []
    for g in props.get("gates", []) or []:
        err = next((p.get("value") for p in g.get("parameters", []) if p.get("name") == "gate_error"), None)
        if err is None: continue
        name, nq = (g.get("gate") or "").lower(), len(g.get("qubits", []))
        if nq == 1 and name in ("sx", "x", "u1", "u2", "u3", "rz", "id"): 
            if name not in ("rz", "id", "u1"): one.append(err)      # virtual / idle gates are error-free and would drag the median to zero
        elif nq == 2 and name in ("cx", "ecr", "cz", "rzz"): two.append(err)
    for q in props.get("qubits", []) or []:
        for item in q:
            nm, v, u = item.get("name"), item.get("value"), item.get("unit", "us")
            if nm == "readout_error": ro.append(v)
            elif nm == "T1" and v: t1.append(v * TO_US.get(u, 1.0))
            elif nm == "T2" and v: t2.append(v * TO_US.get(u, 1.0))
    return dict(p1=_med(one), p2=_med(two), readout=_med(ro), t1_us=_med(t1), t2_us=_med(t2), source="ibm backend properties", counts=dict(one_qubit_gates=len(one), two_qubit_gates=len(two), qubits=len(ro)),
                device=props.get("backend_name") or props.get("backend") or "")

def from_iqm(obs: dict) -> dict:
    rows = obs.get("observations", obs) if isinstance(obs, dict) else obs
    one, two, ro, t1, t2 = [], [], [], [], []
    items = rows.items() if isinstance(rows, dict) else ((r.get("dut_field") or r.get("name", ""), r.get("value")) for r in rows)
    for k, v in items:
        k = str(k).lower()
        if not isinstance(v, (int, float)): continue
        if "fidelity" in k and "cz" in k: two.append(1 - v)
        elif "fidelity" in k and ("prx" in k or "single" in k or "gate" in k): one.append(1 - v)
        elif "readout" in k and "fidelity" in k: ro.append(1 - v)
        elif "t1" in k: t1.append(v * (1e6 if v < 1 else 1.0))        # seconds -> us when given in seconds
        elif "t2" in k: t2.append(v * (1e6 if v < 1 else 1.0))
    return dict(p1=_med(one), p2=_med(two), readout=_med(ro), t1_us=_med(t1), t2_us=_med(t2), source="iqm calibration observations", counts=dict(one_qubit_gates=len(one), two_qubit_gates=len(two), qubits=len(ro)), device=obs.get("name", "") if isinstance(obs, dict) else "")

def from_flat(d: dict) -> dict:
    g = lambda *ks: next((d[k] for k in ks if k in d), None)
    return dict(p1=g("p1", "single_qubit_error", "one_qubit_error"), p2=g("p2", "two_qubit_error", "cx_error", "cz_error"), readout=g("readout", "readout_error"), t1_us=g("t1_us"), t2_us=g("t2_us"), source="supplied rates", counts={}, device=d.get("device", ""))

def parse(data: dict) -> dict:
    if not isinstance(data, dict): raise ValueError("calibration data must be a JSON object")
    prof = from_ibm(data) if ("gates" in data and "qubits" in data) else from_iqm(data) if ("observations" in data or any("fidelity" in str(k).lower() for k in data)) else from_flat(data)
    return validate(prof)

def validate(p: dict) -> dict:
    out = dict(p)
    for k in ("p1", "p2", "readout"):
        v = p.get(k)
        if v is None: raise ValueError(f"calibration has no usable value for {k}")
        if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v) or not 0 <= v <= MAX_P: raise ValueError(f"{k} must be a probability between 0 and {MAX_P}")
        out[k] = float(v)
    for k in ("t1_us", "t2_us"):
        v = p.get(k)
        if v is not None and (not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0): raise ValueError(f"{k} must be positive")
    if out.get("t1_us") and out.get("t2_us") and out["t2_us"] > 2 * out["t1_us"] * 1.001: out["warning"] = "T2 exceeds 2*T1, which is unphysical; check the units"
    out["coupling"] = "linear"
    out["note"] = f"Emulated from {p.get('source', 'supplied')} calibration" + (f" of {p['device']}" if p.get("device") else "") + f": 1q {out['p1']:.4f}, 2q {out['p2']:.4f}, readout {out['readout']:.4f}. An emulation, not the device."
    return out
