"""Execution backends: local exact sim, device-noise emulator (linear coupling), IQM Resonance (real hardware, optional)."""
from __future__ import annotations
import os, time, uuid, math, sim
from circuit_agent import to_qasm

def _load_local_env():
    path = os.path.join(os.path.dirname(__file__), ".env")
    if not os.path.exists(path): return
    with open(path, encoding="utf-8") as env_file:
        for line in env_file:
            line=line.strip()
            if not line or line.startswith("#") or "=" not in line: continue
            key, value=line.split("=", 1); key=key.strip(); value=value.strip().strip('"').strip("'")
            if value and key not in os.environ: os.environ[key]=value
_load_local_env()

PROFILES = {"emulated_superconducting": dict(p1=0.001, p2=0.01, readout=0.02, coupling="linear", note="Generic superconducting-like profile (1q 0.1%, 2q 1%, readout 2%). An emulation, not a real device.")}

IQM_URL = "https://cocos.resonance.meetiqm.com/"; IQM_DEVICE = "garnet"      # Garnet: 20-qubit superconducting device on IQM Resonance

def available():
    return _available_base() + available_extra()
def _available_base():
    tok = bool(os.getenv("IQM_API_KEY") or os.getenv("RESONANCE_API_KEY"))
    try: import iqm.qiskit_iqm; have = True
    except Exception: have = False
    return [dict(id="local", name="Local exact simulator", real=False, ok=True),
            dict(id="emulated", name="Noisy device emulator (linear coupling)", real=False, ok=True, note=PROFILES["emulated_superconducting"]["note"]),
            dict(id="iqm", name="IQM Garnet (real hardware, 20 qubits)", real=True, ok=tok and have,
                 note="Needs IQM_API_KEY (IQM Resonance) and `pip install --no-deps qiskit-iqm iqm-client`." if not (tok and have) else "Configured. Jobs run on IQM Garnet through IQM Resonance and use your Resonance credits.")]

def _have(mod):
    try: __import__(mod); return True
    except Exception: return False
def available_extra():
    ibm_tok = bool(os.getenv("IBM_QUANTUM_TOKEN") or os.getenv("QISKIT_IBM_TOKEN"))
    aws = bool(os.getenv("AWS_ACCESS_KEY_ID") and os.getenv("AWS_SECRET_ACCESS_KEY")) and bool(os.getenv("QRA_BRAKET_DEVICE_ARN"))
    return [dict(id="ibm", name="IBM Quantum (real hardware, least busy device)", real=True, ok=ibm_tok and _have("qiskit_ibm_runtime"),
                 note="Needs IBM_QUANTUM_TOKEN and `pip install qiskit-ibm-runtime`." if not (ibm_tok and _have("qiskit_ibm_runtime")) else "Configured. Jobs run on the least busy IBM device."),
            dict(id="braket", name="AWS Braket (real hardware or managed simulator)", real=True, ok=aws and _have("braket.aws"),
                 note="Needs AWS credentials, QRA_BRAKET_DEVICE_ARN and `pip install amazon-braket-sdk`." if not (aws and _have("braket.aws")) else "Configured for the device in QRA_BRAKET_DEVICE_ARN.")]

_jobs = {}

def run_local(c, shots): return dict(counts=sim.run_shots(c, shots), backend="local", real=False)
def run_emulated(c, shots, profile="emulated_superconducting"):
    """`profile` is a built-in name or a validated calibration dict from noise_import.parse()."""
    if isinstance(profile, dict):
        import noise_import; P = noise_import.validate(profile)
    else: P = PROFILES[profile]
    t = sim.transpile_linear(c)
    return dict(counts=sim.run_shots(t, shots, noise=P["p1"], noise2=P["p2"], readout=P["readout"]), backend="emulated", real=False, profile=P, transpiled_stats=sim.stats(t), note=P["note"])

def _submit(dev, sampler, c, shots):
    """Everything except the network call: QASM -> qiskit circuit -> transpile for the device -> sampler job. Tested offline with a fake backend."""
    from qiskit import QuantumCircuit
    from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
    qc = QuantumCircuit.from_qasm_str(to_qasm(sim.lower(c))); isa = generate_preset_pass_manager(backend=dev, optimization_level=1).run(qc)
    return sampler.run([isa], shots=shots)

def _iqm_backend():
    from iqm.qiskit_iqm import IQMProvider
    tok = os.getenv("IQM_API_KEY") or os.getenv("RESONANCE_API_KEY")
    return IQMProvider(IQM_URL + os.getenv("IQM_DEVICE", IQM_DEVICE), token=tok).get_backend()

def submit_iqm(c, shots, backend=None, owner=None):
    """QASM -> qiskit circuit (with measurements) -> transpile to IQM's native gates and the device topology -> run on IQM Resonance."""
    from qiskit import QuantumCircuit, transpile
    dev = backend if backend is not None else _iqm_backend()
    if c["n"] > dev.num_qubits: raise ValueError(f"{dev.name} has {dev.num_qubits} qubits")
    qc = QuantumCircuit.from_qasm_str(to_qasm(sim.lower(c))); isa = transpile(qc, backend=dev, optimization_level=1)
    job = dev.run(isa, shots=shots); jid = uuid.uuid4().hex; _jobs[jid] = dict(job=job, device=f"IQM {os.getenv('IQM_DEVICE', IQM_DEVICE).capitalize()}", t=time.time(), n=c["n"], owner=owner)
    return dict(job_id=jid, backend="iqm", real=True, device=_jobs[jid]["device"], status="queued")

def to_sim_order(counts):
    """Qiskit/Braket-style counts print the highest qubit first; the simulator prints qubit 0 first. Reverse each key so hardware and simulation compare bit for bit."""
    out = {}
    for k, v in dict(counts).items():
        key = str(k).replace(" ", "")[::-1]; out[key] = out.get(key, 0) + int(v)
    return out

def job_status(jid, owner=None):
    j = _jobs.get(jid)
    if not j or (owner is not None and j.get("owner") != owner): return dict(error="unknown job")
    if j.get("kind") == "braket":
        st = j["job"].state()
        out = dict(job_id=jid, device=j["device"], status=st, real=True)
        if st.upper() == "COMPLETED":
            result = j["job"].result(); measured = list(result.measured_qubits)
            counts = {}
            for bits, count in result.measurement_counts.items():
                ordered = ["0"] * j["n"]
                for q, bit in zip(measured, str(bits)): ordered[q] = bit
                key = "".join(ordered); counts[key] = counts.get(key, 0) + int(count)
            out["counts"] = counts
        return out
    st = str(j["job"].status())
    out = dict(job_id=jid, device=j["device"], status=st, real=True)
    if st.upper().endswith("DONE"):
        r = j["job"].result(); cts = r.get_counts() if hasattr(r, "get_counts") else dict(r[0].data.c.get_counts())
        out["counts"] = to_sim_order(cts)
    return out


# ------------------------------------------------------------------ IBM Quantum and AWS Braket
def submit_ibm(c, shots, service=None, backend=None, owner=None):
    """OpenQASM -> qiskit circuit -> transpile for the least busy device -> SamplerV2 job. `service` / `backend` are injectable for offline tests."""
    from qiskit import QuantumCircuit
    from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
    if service is None:
        from qiskit_ibm_runtime import QiskitRuntimeService
        service = QiskitRuntimeService(channel="ibm_quantum_platform", token=os.getenv("IBM_QUANTUM_TOKEN") or os.getenv("QISKIT_IBM_TOKEN"))
    dev = backend or service.least_busy(operational=True, simulator=False, min_num_qubits=c["n"])
    qc = QuantumCircuit.from_qasm_str(to_qasm(sim.lower(c))); isa = generate_preset_pass_manager(backend=dev, optimization_level=1).run(qc)
    from qiskit_ibm_runtime import SamplerV2
    job = SamplerV2(mode=dev).run([isa], shots=shots); jid = uuid.uuid4().hex
    _jobs[jid] = dict(job=job, device=f"IBM {getattr(dev, 'name', 'device')}", t=time.time(), n=c["n"], owner=owner); return dict(job_id=jid, backend="ibm", real=True, device=_jobs[jid]["device"], status="queued")

_BRAKET = {"h": "h", "x": "x", "y": "y", "z": "z", "s": "s", "t": "t", "sdg": "si", "tdg": "ti", "id": "i", "cx": "cnot", "cz": "cz", "swap": "swap", "ccx": "ccnot"}
def to_braket(c):
    from braket.circuits import Circuit
    b = Circuit()
    for g in sim.lower(c)["gates"]:
        n, q = g["g"], g["q"]
        if n in ("rx", "ry", "rz"): getattr(b, n)(*q, g["theta"])
        elif n == "cp": b.cphaseshift(q[0], q[1], g["theta"])
        elif n in _BRAKET: getattr(b, _BRAKET[n])(*q)
        else: raise ValueError(f"gate {n} has no Braket mapping")
    return b

def submit_braket(c, shots, device=None, owner=None):
    if device is None:
        from braket.aws import AwsDevice
        device = AwsDevice(os.environ["QRA_BRAKET_DEVICE_ARN"])
    task = device.run(to_braket(c), shots=shots); jid = uuid.uuid4().hex
    _jobs[jid] = dict(job=task, device=f"AWS Braket {getattr(device, 'name', '')}".strip(), t=time.time(), n=c["n"], kind="braket", owner=owner); return dict(job_id=jid, backend="braket", real=True, device=_jobs[jid]["device"], status="queued")

# ------------------------------------------------------------------ hardware vs simulation
def compare_with_simulation(c, counts):
    """Compare measured counts with the exact ideal distribution and say whether a cheap classical baseline already explains the circuit."""
    import numpy as np
    n = c["n"]; counts = {str(k): int(v) for k, v in counts.items() if int(v) > 0}
    if not counts: raise ValueError("no counts to compare")
    if any(len(k) != n or set(k) - {"0", "1"} for k in counts): raise ValueError(f"counts must be {n}-bit strings (qubit 0 first)")
    shots = sum(counts.values()); p = np.abs(sim.statevector(c)) ** 2; ideal = {format(i, f"0{n}b"): float(x) for i, x in enumerate(p) if x > 1e-12}
    meas = {k: v / shots for k, v in counts.items()}; keys = set(ideal) | set(meas)
    tvd = 0.5 * sum(abs(ideal.get(k, 0) - meas.get(k, 0)) for k in keys); hel = sum(math.sqrt(ideal.get(k, 0) * meas.get(k, 0)) for k in keys) ** 2
    leak = sum(v for k, v in meas.items() if k not in ideal)
    try:
        import mps; base = mps.baseline_verdict(c)
    except Exception as e: base = dict(available=False, reason=str(e)[:100])
    # sampling error of the TVD with this many shots: roughly sqrt(2^n / shots) for a full-support distribution
    floor = min(0.5, math.sqrt(len(ideal) / shots) / 2)
    return dict(shots=shots, total_variation_distance=tvd, hellinger_fidelity=hel, weight_outside_ideal_support=leak, shot_noise_floor=floor,
                reading=("matches the ideal distribution within shot noise" if tvd <= 2 * floor else "deviates from the ideal distribution beyond shot noise: hardware noise, readout error or crosstalk"),
                classical_baseline=base,
                note="A good match shows the device ran this circuit; it is not evidence of quantum advantage. If the classical baseline reproduces the ideal state cheaply, a classical method does the same job.")
