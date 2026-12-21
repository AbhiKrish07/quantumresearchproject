"""QKD interchange: export simulator results as JSON/CSV, and analyse a measured key-exchange log (any vendor that can dump CSV) with the same
estimators the simulator uses (Wilson interval, finite-key length, abort threshold). Analysis of a log is an ESTIMATE from the submitted numbers;
it is not a security certificate and says so in every result."""
from __future__ import annotations
import csv, io, json, math
import numpy as np
import qkd_core as K

MAX_ROWS = 5_000_000
ALIASES = {"alice_basis": ("alice_basis", "a_basis", "tx_basis", "basis_a", "alice_bas"), "alice_bit": ("alice_bit", "a_bit", "tx_bit", "bit_a", "alice_value", "alice"),
           "bob_basis": ("bob_basis", "b_basis", "rx_basis", "basis_b", "bob_bas"), "bob_bit": ("bob_bit", "b_bit", "rx_bit", "bit_b", "bob_value", "bob"),
           "click": ("click", "detected", "detection", "valid", "d")}
EC_EFFICIENCY = 1.16     # typical Cascade/LDPC reconciliation efficiency f; leak_EC = f * n * h(Q)

def _flatten(d, prefix=""):
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict): yield from _flatten(v, key + ".")
        elif isinstance(v, (list, tuple)): yield key, json.dumps(v) if len(json.dumps(v)) < 200 else f"[{len(v)} items]"
        else: yield key, v

def result_to_json(result: dict) -> str:
    def default(o):
        if isinstance(o, (np.integer,)): return int(o)
        if isinstance(o, (np.floating,)): return float(o)
        if isinstance(o, np.ndarray): return o.tolist()
        return str(o)
    return json.dumps(dict(format="qra-qkd-result/1", note="Software simulation result unless 'source' says otherwise.", result=result), default=default, indent=1)

def result_to_csv(result: dict) -> str:
    """Two columns key,value over the flattened scalar fields (opens in Excel/Sheets; lists become JSON text or an item count)."""
    buf = io.StringIO(); w = csv.writer(buf); w.writerow(["field", "value"])
    for k, v in _flatten(result): w.writerow([k, v])
    return buf.getvalue()

def _col(header, want):
    low = {h.strip().lower(): h for h in header}
    for a in ALIASES[want]:
        if a in low: return low[a]
    return None
def _bit(x):
    x = str(x).strip().lower()
    if x in ("0", "1"): return int(x)
    if x in ("+", "h", "x", "true"): return 1
    if x in ("-", "v", "z", "false"): return 0
    raise ValueError(f"cannot read bit/basis value '{x}'")

def parse_log(text: str):
    """CSV with columns for Alice/Bob bits (required) and optionally bases and a click flag. Returns dict of numpy arrays."""
    rd = csv.reader(io.StringIO(text.strip())); header = next(rd, None)
    if not header: raise ValueError("empty log")
    cols = {k: _col(header, k) for k in ALIASES}
    if not cols["alice_bit"] or not cols["bob_bit"]: raise ValueError("log needs Alice and Bob bit columns (e.g. alice_bit,bob_bit)")
    idx = {k: header.index(v) for k, v in cols.items() if v}; rows = {k: [] for k in idx}; n = 0
    for r in rd:
        if not r or not any(x.strip() for x in r): continue
        n += 1
        if n > MAX_ROWS: raise ValueError(f"log has more than {MAX_ROWS} rows")
        for k, i in idx.items():
            try: rows[k].append(_bit(r[i]))
            except IndexError: raise ValueError(f"row {n + 1} is short")
    if n == 0: raise ValueError("log has no data rows")
    return {k: np.array(v, dtype=np.int8) for k, v in rows.items()}

def analyse_log(text: str, *, pulses_sent: int = 0, duration_s: float = 0.0, ec_efficiency: float = EC_EFFICIENCY, test_fraction: float = 0.1) -> dict:
    d = parse_log(text); n_rows = len(d["alice_bit"])
    keep = np.ones(n_rows, bool)
    if "click" in d: keep &= d["click"] == 1
    if "alice_basis" in d and "bob_basis" in d: keep &= d["alice_basis"] == d["bob_basis"]; bases = True
    else: bases = False
    a, b = d["alice_bit"][keep], d["bob_bit"][keep]; k = int(len(a))
    if k < 50: raise ValueError(f"only {k} usable sifted bits: too few to estimate an error rate")
    errors = int((a != b).sum()); q = errors / k; ci = K.wilson(errors, k); upper = K.wilson(errors, k, K.Z_PE)["high"]
    # the whole sifted sample is revealed for the estimate in a log analysis; the key part that remains secret is the sifted key minus a test sample
    m = max(1, int(round(k * test_fraction))); n_key = k - m
    leak = int(math.ceil(ec_efficiency * n_key * K.h2(q))); L = K.key_length(n_key, upper, leak) if upper < K.QBER_ABORT else 0
    out = dict(source="uploaded device log", rows=n_rows, sifted=k, sifting_ratio=k / n_rows, errors=errors, qber=q, qber_ci95=ci, qber_upper_bound=upper, abort_threshold=K.QBER_ABORT,
               decision="abort: error rate too high for a secure key" if upper >= K.QBER_ABORT else "key can be distilled", error_correction_leak_bits=leak, secret_key_bits=int(L),
               assumptions=dict(ec_efficiency=ec_efficiency, test_fraction=test_fraction, bases_used_for_sifting=bases, finite_key="simplified Tomamichel-style bound, eps_pe=%g eps_pa=%g" % (K.EPS_PE, K.EPS_PA)),
               warning="Estimate from the submitted log only. Not a security certification: it does not check the source, detectors, side channels or authentication.")
    if bases:
        for name, bv in (("z", 0), ("x", 1)):
            sel = d["alice_basis"][keep] == bv
            if sel.sum(): out[f"qber_{name}"] = float((a[sel] != b[sel]).mean())
    if pulses_sent and pulses_sent >= n_rows: out["secret_bits_per_pulse"] = L / pulses_sent
    if duration_s and duration_s > 0: out["secret_key_rate_bps"] = L / duration_s
    return out
