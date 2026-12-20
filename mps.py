"""Matrix-product-state (MPS) classical simulator: the strong classical baseline for shallow / low-entanglement circuits.
numpy only. Supports 1- and 2-qubit gates (non-adjacent pairs are routed with swaps). Bond dimension is capped at `chi`;
the discarded Schmidt weight is tracked, so the result reports how trustworthy the truncation was (not just a fidelity guess)."""
from __future__ import annotations
import math, time, numpy as np
import sim

def _gate(g):
    name = g["g"].lower()
    if name in sim.G1: return sim.G1[name]
    if name in ("rx", "ry", "rz"): return sim.rot(name, g["theta"])
    if name == "cp": return np.diag([1, 1, 1, np.exp(1j * g["theta"])])
    if name in ("cx", "cz", "swap"): return {"cx": sim.CX, "cz": sim.CZ, "swap": sim.SW}[name]
    raise ValueError(f"MPS baseline supports 1- and 2-qubit gates only (got '{name}')")

class MPS:
    def __init__(s, n, chi=32, cutoff=1e-12):
        s.n, s.chi, s.cutoff = n, int(chi), cutoff
        s.A = [np.zeros((1, 2, 1), dtype=complex) for _ in range(n)]
        for a in s.A: a[0, 0, 0] = 1
        s.discarded = 0.0; s.max_bond = 1; s.center = 0
    def _move_center(s, t):
        """keep the state in mixed-canonical form so SVD truncation is optimal and norms are exact"""
        while s.center < t:
            c = s.center; l, _, r = s.A[c].shape; qm, rm = np.linalg.qr(s.A[c].reshape(l * 2, r))
            s.A[c] = qm.reshape(l, 2, -1); s.A[c + 1] = np.tensordot(rm, s.A[c + 1], axes=(1, 0)); s.center += 1
        while s.center > t:
            c = s.center; l, _, r = s.A[c].shape; qm, rm = np.linalg.qr(s.A[c].reshape(l, 2 * r).T)
            s.A[c] = qm.T.reshape(-1, 2, r); s.A[c - 1] = np.tensordot(s.A[c - 1], rm.T, axes=(2, 0)); s.center -= 1
    def apply1(s, U, q): s.A[q] = np.einsum("ab,lbr->lar", U, s.A[q])
    def _apply2_adjacent(s, U, q):            # U acts on (q, q+1); first index is qubit q
        s._move_center(q); a, b = s.A[q], s.A[q + 1]; l, r = a.shape[0], b.shape[2]
        theta = np.einsum("lir,rjm->lijm", a, b); theta = np.einsum("abij,lijm->labm", U.reshape(2, 2, 2, 2), theta)
        u, sv, vh = np.linalg.svd(theta.reshape(l * 2, 2 * r), full_matrices=False)
        keep = max(1, min(s.chi, int((sv > s.cutoff * sv[0]).sum())))
        tot = float((sv ** 2).sum()); s.discarded += float((sv[keep:] ** 2).sum()) / max(tot, 1e-300)
        sv = sv[:keep]; sv = sv / math.sqrt(float((sv ** 2).sum()))       # centre tensor holds the global norm, so this is exact
        s.A[q] = u[:, :keep].reshape(l, 2, keep); s.A[q + 1] = (np.diag(sv) @ vh[:keep]).reshape(keep, 2, r); s.center = q + 1; s.max_bond = max(s.max_bond, keep)
    def apply2(s, U, q1, q2):
        if q1 == q2: raise ValueError("two-qubit gate needs distinct qubits")
        if q1 > q2:                                          # reorder so the lower index comes first
            P = sim.SW; U = P @ U @ P; q1, q2 = q2, q1
        for k in range(q2 - 1, q1, -1): s._apply2_adjacent(sim.SW, k)       # move q2 next to q1
        s._apply2_adjacent(U, q1)
        for k in range(q1 + 1, q2): s._apply2_adjacent(sim.SW, k)           # move it back
    def run(s, circuit):
        for g in circuit["gates"]:
            U = _gate(g); q = g["q"]
            if len(q) == 1: s.apply1(U, q[0])
            elif len(q) == 2: s.apply2(U, q[0], q[1])
            else: raise ValueError("MPS baseline supports 1- and 2-qubit gates only")
        return s
    def to_vector(s):
        v = s.A[0]
        for a in s.A[1:]: v = np.tensordot(v, a, axes=(v.ndim - 1, 0))
        return v.reshape(-1)
    def memory_bytes(s): return int(sum(a.size for a in s.A) * 16)

def dense(circuit):
    """exact state for the fidelity check (no 8-qubit cap, 1- and 2-qubit gates only)"""
    n = circuit["n"]; psi = np.zeros(2 ** n, dtype=complex); psi[0] = 1
    for g in circuit["gates"]:
        psi = sim._applyk(psi, _gate(g), g["q"], n)
    return psi

def classical_check(circuit, chi=32, exact_limit=16):
    """Gatekeeper: can a bond-dimension-`chi` MPS reproduce this circuit? Returns verdict + evidence."""
    n = circuit["n"]; t = time.perf_counter(); m = MPS(n, chi).run(circuit); t_mps = time.perf_counter() - t
    out = dict(n=n, chi=chi, max_bond_used=m.max_bond, discarded_weight=m.discarded, mps_ms=round(t_mps * 1000, 2), mps_bytes=m.memory_bytes(),
               statevector_bytes=16 * 2 ** n, fidelity=None)
    if n <= exact_limit:
        t = time.perf_counter(); psi = dense(circuit); out["dense_ms"] = round((time.perf_counter() - t) * 1000, 2)
        out["fidelity"] = float(abs(np.vdot(psi, m.to_vector())) ** 2)
        ok = out["fidelity"] >= .99
    else: ok = m.discarded <= 1e-3       # too large for an exact check: rely on the tracked truncation error
    out["classical_reproduces"] = bool(ok)
    out["verdict"] = ("A classical MPS reproduces this circuit's state (fidelity >= 0.99): no evidence of a quantum advantage from this circuit alone." if ok
                      else "The bond-dimension-capped MPS does not reproduce this circuit: entanglement exceeds the classical budget, so a classical shortcut is not available at this chi.")
    return out

def baseline_verdict(circuit, threshold=.99):
    """For a user's circuit (<= 8 qubits in the simulator): the smallest MPS bond dimension that reproduces it, and a plain-language reading.
    At this size an exact statevector is trivial, so the point is how much entanglement the circuit needs, which is what decides whether a classical tensor network scales."""
    n = circuit["n"]; cap = 2 ** (n // 2)                      # bond dimension beyond this is never needed for n qubits
    if n < 2: return dict(available=False, reason="needs at least 2 qubits")
    try: psi = dense(circuit)
    except ValueError as e: return dict(available=False, reason=str(e))
    levels, rows, need = sorted({1, 2, 4, 8, 16, cap} & set(range(1, cap + 1))), [], None
    for chi in levels:
        f = float(abs(np.vdot(psi, MPS(n, chi).run(circuit).to_vector())) ** 2); rows.append(dict(chi=chi, fidelity=round(f, 4)))
        if need is None and f >= threshold: need = chi
    frac = need / cap if need else 1.0
    if need == 1: text = "Product state: no entanglement, so a classical simulator handles it trivially at any size."
    elif need <= 2 or frac <= .25: text = f"Low entanglement: a bond-dimension-{need} tensor network reproduces it (fidelity >= {threshold}). Scaled to many more qubits this circuit family stays classically cheap, so it alone would not show a quantum advantage."
    elif frac < 1: text = f"Moderate entanglement: bond dimension {need} of a possible {cap}. Classical tensor networks still work here, but the cost grows quickly with qubit count."
    else: text = f"Highly entangled: needs the full bond dimension {cap}. Classical tensor networks have no shortcut for this circuit as it grows."
    return dict(available=True, qubits=n, bond_dimension_needed=need, max_bond_dimension=cap, threshold=threshold, curve=rows, reading=text,
                caveat=f"Exact simulation of {n} qubits is trivial; this reports the entanglement the circuit needs, a necessary condition for any advantage, not proof of one.")
