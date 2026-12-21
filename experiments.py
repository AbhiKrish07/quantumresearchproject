"""Simulation-backed experiments. Each returns plain data (series + summary) so the UI can chart it and the reproduce step can judge claims numerically."""
from __future__ import annotations
import math, numpy as np
import sim, algorithms as A

CATALOG = {
    "trainability_depth": dict(desc="QML trainability: paired local/global cost gradient variance across circuit depths, with seeded initializations and bootstrap intervals", params=dict(n=3, depths=[1, 2, 4, 6], samples=24, seed=17), tests="gradient_depth_comparison"),
    "grover_curve": dict(desc="Grover search: success probability vs number of iterations", params=dict(n=3, marked="101"), tests="optimal_iterations"),
    "barren_plateau": dict(desc="Variance of a cost-function gradient vs qubit count for random hardware-efficient circuits; cost='global' (Z on all qubits) or 'local' (Z on qubit 0)",
                           params=dict(ns=[2, 3, 4, 5, 6], layers=6, samples=40, cost="global"), tests="exponential_decay"),
    "vqe": dict(desc="VQE with a hardware-efficient ansatz on the transverse-field Ising chain; energy vs optimisation step", params=dict(n=3, layers=2, steps=60, g=1.0), tests="converges"),
    "grover_vs_classical": dict(desc="Quantum advantage in query count: Grover search vs the best classical unstructured search, measured for 2 to 8 qubits (database size N=2^n)", params=dict(nmax=8, trials=400), tests="quadratic_speedup"),
    "mps_baseline": dict(desc="Classical-baseline gatekeeper: can a matrix-product-state (tensor-network) simulator with a capped bond dimension reproduce a hardware-efficient circuit? Fidelity vs circuit depth for several bond dimensions, plus a 40-qubit GHZ memory comparison", params=dict(qubits=12, depths=[1, 2, 4, 6, 8], chis=[2, 4, 8, 16, 32], seed=7), tests="classical_baseline"),
    "state_memory": dict(desc="Why classical simulation cannot keep up: memory needed to store an n-qubit state exactly vs the n qubits themselves (analytic)", params=dict(nmax=50), tests="exponential_memory"),
    "simulation_cost": dict(desc="Measured run time of exact classical simulation of a fixed-depth circuit as qubits grow, with the doubling factor per added qubit", params=dict(nmin=8, nmax=20, layers=4), tests="exponential_time"),
    "noise_sweep": dict(desc="GHZ-state fidelity vs per-gate depolarizing noise", params=dict(n=3, noises=[0, 0.005, 0.01, 0.02, 0.05]), tests="degrades"),
}

def _p(name, ov):
    p = dict(CATALOG[name]["params"])
    for k, v in (ov or {}).items():
        if k not in p: continue
        if isinstance(v, (list, tuple)) and not isinstance(p[k], (list, tuple)): v = v[-1] if v else p[k]      # a planner may send [2, 4] for a single number: use the largest/last
        p[k] = v
    return p

def grover_curve(n=3, marked="101", **_):
    n = int(n); marked = str(marked).zfill(n)[-n:]; N = 2 ** n; opt = max(1, round(math.pi / 4 * math.sqrt(N))); xs, ys = [], []
    for k in range(0, 2 * opt + 2):
        psi = sim.statevector(A.grover(n, marked, k) if k else {"n": n, "gates": [{"g": "h", "q": [i]} for i in range(n)]})
        xs.append(k); ys.append(float(abs(psi[int(marked, 2)]) ** 2))
    peak = int(np.argmax(ys))
    return dict(series=[dict(name="measured P(marked)", x=xs, y=ys), dict(name="theory sin^2((2k+1)theta)", x=xs, y=[math.sin((2 * k + 1) * math.asin(1 / math.sqrt(N))) ** 2 for k in xs])],
                summary=dict(n=n, marked=marked, peak_iteration=peak, peak_probability=ys[peak], theory_optimal_iteration=opt, classical_queries=N // 2, quantum_queries=peak),
                xlabel="Grover iterations", ylabel="success probability", circuit=A.grover(n, marked))

def _cost_grad(n, layers, th, cost, i):
    def f(t):
        psi = sim.statevector(A.vqc(n, layers, t)); return sim.pauli_expect(psi, ("Z" * n) if cost == "global" else "Z" + "I" * (n - 1), n)
    a, b = th.copy(), th.copy(); a[i] += math.pi / 2; b[i] -= math.pi / 2
    return (f(a) - f(b)) / 2

def trainability_depth(n=3, depths=(1, 2, 4, 6), samples=24, seed=17, **_):
    """Small, reproducible paired experiment; no claim of quantum advantage."""
    if type(n) is not int or not 2 <= n <= 6: raise ValueError("n must be an integer from 2 to 6")
    if type(samples) is not int or not 4 <= samples <= 64: raise ValueError("samples must be 4..64")
    if not isinstance(depths, (list, tuple)) or not 1 <= len(depths) <= 8 or any(type(d) is not int or not 1 <= d <= 8 for d in depths): raise ValueError("depths must contain 1..8 integers, each from 1 to 8")
    if type(seed) is not int or not 0 <= seed <= 2**32-1: raise ValueError("seed must be a 32-bit nonnegative integer")
    depths = sorted(set(depths)); rng = np.random.default_rng(seed)
    bootstrap = np.random.default_rng(seed + 1)
    rows, series = [], []
    for depth in depths:
        theta = rng.uniform(0, 2 * math.pi, (samples, A.n_params(n, depth)))
        for cost in ("local", "global"):
            gradients = np.array([_cost_grad(n, depth, t, cost, 0) for t in theta])
            boot = np.var(gradients[bootstrap.integers(0, samples, size=(200, samples))], axis=1, ddof=1)
            low, high = np.quantile(boot, [.025, .975])
            rows.append(dict(depth=depth, cost=cost, variance=float(np.var(gradients, ddof=1)), ci95=[float(low), float(high)], mean_absolute_gradient=float(np.mean(abs(gradients))), gradients=gradients.tolist()))
    for cost in ("local", "global"):
        selected = [r for r in rows if r["cost"] == cost]
        series.append(dict(name=f"{cost} cost gradient variance", x=depths, y=[r["variance"] for r in selected], lower=[r["ci95"][0] for r in selected], upper=[r["ci95"][1] for r in selected]))
    return dict(series=series, measurements=rows, seed=seed, xlabel="ansatz layers", ylabel="gradient variance",
                summary=dict(n=n, depths=depths, samples=samples, seed=seed, method="parameter-shift derivative of the first RY parameter; paired initializations; sample variance; 200 percentile-bootstrap resamples",
                             note="Small ideal simulations compare trainability of local Z0 and global Z-product costs. Finite depth samples do not prove a barren plateau or quantum advantage; bootstrap intervals are approximate."))

def barren_plateau(ns=(2, 3, 4, 5, 6), layers=6, samples=40, cost="global", **_):
    rng = np.random.default_rng(1); xs, ys, errs = [], [], []
    for n in ns:
        n = int(n); g = [_cost_grad(n, int(layers), rng.uniform(0, 2 * math.pi, A.n_params(n, int(layers))), cost, 0) for _ in range(int(samples))]
        v = float(np.var(g)); xs.append(n); ys.append(math.log10(max(v, 1e-12)))
    slope, icpt = np.polyfit(xs, ys, 1); fit = np.polyval([slope, icpt], xs)
    r2 = 1 - float(np.sum((np.array(ys) - fit) ** 2) / max(np.sum((np.array(ys) - np.mean(ys)) ** 2), 1e-12))
    return dict(series=[dict(name=f"log10 Var[dC/dtheta] ({cost} cost)", x=xs, y=ys), dict(name="linear fit", x=xs, y=[float(v) for v in fit])],
                summary=dict(cost=cost, layers=int(layers), samples=int(samples), slope_log10_per_qubit=float(slope), r2=r2, variance_ratio_per_qubit=float(10 ** slope)),
                xlabel="qubits", ylabel="log10 gradient variance")

def tfim(n, g): return [(-1.0, "I" * i + "ZZ" + "I" * (n - i - 2)) for i in range(n - 1)] + [(-float(g), "I" * i + "X" + "I" * (n - i - 1)) for i in range(n)]

def vqe(n=3, layers=2, steps=60, g=1.0, **_):
    n, layers, steps = int(n), int(layers), int(steps); H = tfim(n, g); e0 = float(np.linalg.eigvalsh(sim.ham_matrix(H, n))[0])
    rng = np.random.default_rng(3); th = rng.uniform(-0.3, 0.3, A.n_params(n, layers)); m = np.zeros_like(th); v = np.zeros_like(th); hist = []
    E = lambda t: sim.energy(sim.statevector(A.vqc(n, layers, t)), H, n)
    for s in range(1, steps + 1):
        hist.append(E(th)); gr = np.zeros_like(th)
        for i in range(len(th)):
            a, b = th.copy(), th.copy(); a[i] += math.pi / 2; b[i] -= math.pi / 2; gr[i] = (E(a) - E(b)) / 2
        m = .9 * m + .1 * gr; v = .999 * v + .001 * gr ** 2; th -= 0.15 * (m / (1 - .9 ** s)) / (np.sqrt(v / (1 - .999 ** s)) + 1e-8)
    hist.append(E(th))
    return dict(series=[dict(name="VQE energy", x=list(range(len(hist))), y=[float(h) for h in hist]), dict(name="exact ground energy", x=[0, len(hist) - 1], y=[e0, e0])],
                summary=dict(n=n, layers=layers, steps=steps, exact_ground=e0, final_energy=float(hist[-1]), abs_error=float(hist[-1] - e0), rel_error=float(abs(hist[-1] - e0) / abs(e0))),
                xlabel="optimisation step", ylabel="energy", circuit=A.vqc(n, layers, th))

def noise_sweep(n=3, noises=(0, 0.005, 0.01, 0.02, 0.05), **_):
    n = int(n); c = sim.ghz(n); xs, ys = [], []
    for p in noises:
        counts = sim.run_shots(c, 1000, noise=float(p), seed=5); good = counts.get("0" * n, 0) + counts.get("1" * n, 0); xs.append(float(p)); ys.append(good / 1000)
    return dict(series=[dict(name="P(000..0 or 111..1)", x=xs, y=ys)], summary=dict(n=n, ideal=ys[0], at_max_noise=ys[-1]), xlabel="gate error rate", ylabel="GHZ success probability", circuit=c)

def grover_vs_classical(nmax=8, trials=400, **_):
    import random, time
    rng = random.Random(11); ns, cl, qu, th = [], [], [], []
    for n in range(2, int(nmax) + 1):
        N = 2 ** n; marked = rng.randrange(N); tot = 0
        for _ in range(int(trials)):                      # classical: sample without replacement until the marked item is found
            order = list(range(N)); rng.shuffle(order); tot += order.index(marked) + 1
        opt = max(1, round(math.pi / 4 * math.sqrt(N))); best_k, best_p = 1, 0.0; bits = format(marked, f"0{n}b")
        for k in range(1, opt + 3):
            p = float(abs(sim.statevector(A.grover(n, bits, k))[marked]) ** 2)
            if p > best_p: best_k, best_p = k, p
        ns.append(n); cl.append(tot / trials); qu.append(best_k); th.append(math.pi / 4 * math.sqrt(N))
    slope = lambda ys: float(np.polyfit(ns, [math.log2(y) for y in ys], 1)[0])
    return dict(series=[dict(name="classical (measured average queries)", x=ns, y=cl), dict(name="Grover (measured optimal iterations)", x=ns, y=qu), dict(name="theory (pi/4)*sqrt(N)", x=ns, y=th)],
                summary=dict(classical_scaling_exponent=round(slope(cl), 3), quantum_scaling_exponent=round(slope(qu), 3), speedup_at_max_n=round(cl[-1] / qu[-1], 2), n_max=ns[-1],
                             note="exponents are the slope of log2(queries) per added qubit: 1.0 means ~N, 0.5 means ~sqrt(N). Advantage is in oracle queries on ideal hardware, not wall-clock time"),
                xlabel="qubits n (database size 2^n)", ylabel="oracle queries")

def state_memory(nmax=50, **_):
    ns = list(range(1, int(nmax) + 1)); gib = [16 * 2 ** n / 2 ** 30 for n in ns]
    n16 = next(n for n, g in zip(ns, gib) if g > 16) if gib[-1] > 16 else None; npb = next((n for n, g in zip(ns, gib) if g > 2 ** 20), None)
    return dict(series=[dict(name="classical memory for the exact state (GiB, log scale: shown as log10)", x=ns, y=[math.log10(max(g, 1e-9)) for g in gib]), dict(name="qubits needed (n)", x=ns, y=[math.log10(n) for n in ns])],
                summary=dict(first_n_over_16GiB=n16, first_n_over_1PiB=npb, gib_at_nmax=gib[-1], bytes_per_amplitude=16, note="analytic: complex128 amplitudes; log10 axis"),
                xlabel="qubits n", ylabel="log10 GiB")

def simulation_cost(nmin=8, nmax=20, layers=4, **_):
    import time
    rng = np.random.default_rng(5); ns, ms = [], []
    for n in range(int(nmin), int(nmax) + 1):
        c = {"n": n, "gates": []}
        for _ in range(int(layers)):
            c["gates"] += [{"g": "ry", "q": [q], "theta": float(rng.uniform(0, 6.28))} for q in range(n)] + [{"g": "cx", "q": [q, (q + 1) % n]} for q in range(n)]
        t = time.perf_counter(); sim.statevector(c); ns.append(n); ms.append((time.perf_counter() - t) * 1000)
    rate = float(np.exp(np.polyfit(ns[-4:], np.log(ms[-4:]), 1)[0]))
    return dict(series=[dict(name="measured run time (ms)", x=ns, y=ms)],
                summary=dict(time_growth_per_added_qubit=round(rate, 2), ms_at_nmax=round(ms[-1], 1), extrapolated_hours_at_30_qubits=round(ms[-1] * rate ** (30 - ns[-1]) / 3.6e6, 1) if ns[-1] < 30 else None, note="measured on this machine with a numpy statevector; cost multiplies by the factor above for every added qubit (memory exactly doubles), so classical simulation is exponential while a quantum device needs one more qubit"),
                xlabel="qubits n", ylabel="milliseconds")

def mps_baseline(qubits=12, depths=(1, 2, 4, 6, 8), chis=(2, 4, 8, 16, 32), seed=7, **_):
    """Honest baseline: random-angle hardware-efficient circuits (RY, RZ + CZ ladder) simulated exactly and with a bond-dimension-capped MPS."""
    import mps as M
    if type(qubits) is not int or not 4 <= qubits <= 14: raise ValueError("qubits must be an integer from 4 to 14")
    if not isinstance(depths, (list, tuple)) or not 1 <= len(depths) <= 8 or any(type(d) is not int or not 1 <= d <= 12 for d in depths): raise ValueError("depths must be 1..8 integers from 1 to 12")
    if not isinstance(chis, (list, tuple)) or not 1 <= len(chis) <= 6 or any(type(c) is not int or not 1 <= c <= 64 for c in chis): raise ValueError("chis must be 1..6 integers from 1 to 64")
    rng = np.random.default_rng(int(seed)); depths = sorted(set(depths)); chis = sorted(set(chis)); series = {c: [] for c in chis}; need = []
    for d in depths:
        circ = A.vqc(qubits, d, rng.uniform(0, 2 * math.pi, A.n_params(qubits, d))); psi = M.dense(circ); first = None
        for c in chis:
            f = float(abs(np.vdot(psi, M.MPS(qubits, c).run(circ).to_vector())) ** 2); series[c].append(f)
            if first is None and f >= .99: first = c
        need.append(first)
    ghz = {"n": 40, "gates": [{"g": "h", "q": [0]}] + [{"g": "cx", "q": [i, i + 1]} for i in range(39)]}; g = M.classical_check(ghz, 4)
    hardest = max((x for x in need if x is not None), default=None)
    return dict(series=[dict(name=f"MPS chi={c}", x=depths, y=series[c]) for c in chis],
                summary=dict(qubits=qubits, bond_dimension_needed_per_depth="; ".join(f"depth {d}: chi {x if x else '>' + str(chis[-1])}" for d, x in zip(depths, need)), chi_cap_tested=chis[-1], fidelity_threshold=.99,
                             verdict=("a bond dimension of at most %d reproduces every tested depth, so these circuits give no evidence of a quantum advantage" % hardest) if None not in need and hardest is not None else "at the deepest circuits the capped MPS fails: entanglement outgrows the classical budget, so a classical shortcut is not available at these bond dimensions",
                             ghz40_comparison="40-qubit GHZ: MPS needs %.1f KB (bond dimension %d); an exact statevector needs %.0f TiB" % (g["mps_bytes"] / 1e3, g["max_bond_used"], g["statevector_bytes"] / 2 ** 40), ghz40_mps_bytes=g["mps_bytes"], ghz40_statevector_bytes=g["statevector_bytes"],
                             note="exact reference is a dense statevector; fidelity = |<exact|MPS>|^2. Random-angle hardware-efficient circuits only: MPS cost depends on the circuit family, so this is a baseline check, not a general proof"),
                xlabel="circuit layers (depth)", ylabel="fidelity to the exact state")

RUN = dict(mps_baseline=mps_baseline, trainability_depth=trainability_depth, grover_vs_classical=grover_vs_classical, state_memory=state_memory, simulation_cost=simulation_cost, grover_curve=grover_curve, barren_plateau=barren_plateau, vqe=vqe, noise_sweep=noise_sweep)

def validate(kind, params=None):
    if kind not in RUN: raise ValueError(f"unknown experiment '{kind}'. choose from {list(RUN)}")
    p = _p(kind, params)
    ranges = {"n": (1, 8), "layers": (1, 10), "samples": (4, 100), "steps": (1, 120), "trials": (1, 2000), "nmin": (2, 20), "nmax": (2, 60 if kind == "state_memory" else 20 if kind == "simulation_cost" else 8)}
    for name, (low, high) in ranges.items():
        if name in p and (type(p[name]) is not int or not low <= p[name] <= high): raise ValueError(f"{name} must be an integer from {low} to {high}")
    if "ns" in p and (not isinstance(p["ns"], (list, tuple)) or not 2 <= len(p["ns"]) <= 8 or any(type(n) is not int or not 2 <= n <= 8 for n in p["ns"]) or len(set(p["ns"])) < 2): raise ValueError("ns must contain 2..8 qubit counts from 2 to 8, with at least two different counts")
    if "noises" in p and (not isinstance(p["noises"], (list, tuple)) or not 1 <= len(p["noises"]) <= 20 or any(type(x) not in (int, float) or not math.isfinite(x) or not 0 <= x <= .5 for x in p["noises"])): raise ValueError("noises must contain 1..20 finite rates from 0 to 0.5")
    if "cost" in p and p["cost"] not in ("local", "global"): raise ValueError("cost must be local or global")
    if "g" in p and (type(p["g"]) not in (int, float) or not math.isfinite(p["g"]) or abs(p["g"]) > 10): raise ValueError("g must be finite and between -10 and 10")
    if "marked" in p and (not isinstance(p["marked"], str) or not 1 <= len(p["marked"]) <= 8 or set(p["marked"]) - {"0", "1"}): raise ValueError("marked must be a binary string of 1..8 bits")
    if "depths" in p:
        max_depth = 8 if kind == "trainability_depth" else 12
        if not isinstance(p["depths"], (list, tuple)) or not 1 <= len(p["depths"]) <= 8 or any(type(d) is not int or not 1 <= d <= max_depth for d in p["depths"]): raise ValueError("invalid depth sweep")
    if "chis" in p and (not isinstance(p["chis"], (list, tuple)) or not 1 <= len(p["chis"]) <= 6 or any(type(c) is not int or not 1 <= c <= 64 for c in p["chis"])): raise ValueError("invalid bond dimensions")
    if "qubits" in p and (type(p["qubits"]) is not int or not 4 <= p["qubits"] <= 14): raise ValueError("invalid MPS qubit count")
    if "seed" in p and (type(p["seed"]) is not int or not 0 <= p["seed"] <= 2**32-1): raise ValueError("invalid seed")
    if kind == "trainability_depth" and (not 2 <= p["n"] <= 6 or p["samples"] > 64): raise ValueError("trainability budget exceeded")
    if kind == "simulation_cost" and p["nmin"] >= p["nmax"]: raise ValueError("nmin must be less than nmax")
    if kind == "vqe" and p["n"] * p["layers"] * p["steps"] > 3000: raise ValueError("VQE budget exceeded: n × layers × steps must be at most 3000")
    return p


def run(kind, params=None):
    p = validate(kind, params)
    out = RUN[kind](**p); out.update(kind=kind, params=p)
    out.setdefault("seed", {"barren_plateau": 1, "vqe": 3, "noise_sweep": 5, "grover_vs_classical": 11, "simulation_cost": 5, "mps_baseline": 7}.get(kind))
    return out
