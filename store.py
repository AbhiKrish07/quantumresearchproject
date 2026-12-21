"""Run library: persists every run, supports listing, side-by-side comparison, and notebook export with seeds/versions."""
import os, io, json, time, platform, sys, glob, tempfile, threading, uuid, hashlib, subprocess, weakref
import numpy as np
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "runs")
_SHARE_LOCK = threading.RLock()
_ENV_LOCK = threading.Lock()
_STATIC_ENV = None

def _runtime_versions():
    """Collect process-level versions once; metadata scans and git spawning are not thread-friendly."""
    global _STATIC_ENV
    with _ENV_LOCK:
        if _STATIC_ENV is None:
            import importlib.metadata
            packages = {}
            for name in ("qiskit", "qiskit-aer", "fastapi", "numpy", "pypdf", "httpx", "pydantic"):
                try: packages[name] = importlib.metadata.version(name)
                except importlib.metadata.PackageNotFoundError: pass
            revision = os.getenv("RAILWAY_GIT_COMMIT_SHA") or os.getenv("SOURCE_VERSION")
            if not revision:
                try: revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=os.path.dirname(os.path.abspath(__file__)), stderr=subprocess.DEVNULL, text=True, timeout=1).strip()
                except Exception: revision = None
            _STATIC_ENV = (packages, revision)
        return dict(_STATIC_ENV[0]), _STATIC_ENV[1]

def _environment():
    packages, revision = _runtime_versions()
    here = os.path.dirname(os.path.abspath(__file__))
    code_sha256 = {}
    for filename in ("sim.py", "algorithms.py", "experiments.py", "circuit_agent.py", "lab.py", "backends.py",
                     "agent.py", "planning.py", "tools.py", "llm.py", "review.py", "mathcheck.py"):
        try:
            with open(os.path.join(here, filename), "rb") as source: code_sha256[filename] = hashlib.sha256(source.read()).hexdigest()
        except OSError: pass
    return dict(python=sys.version.split()[0], numpy=np.__version__, platform=platform.platform(), packages=packages,
                application_revision=revision, code_sha256=code_sha256)

def _read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default

def _atomic_json(path, data):
    """Publish complete JSON from a closed temporary file on the same filesystem."""
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory,
                                         prefix=".qra-", suffix=".tmp", delete=False) as f:
            temporary = f.name
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None and os.path.exists(temporary):
            os.unlink(temporary)

_OWNER_LOCKS = weakref.WeakValueDictionary()
_OWNER_LOCKS_MUTEX = threading.Lock()


def owner_guard(owner):
    with _OWNER_LOCKS_MUTEX:
        lock = _OWNER_LOCKS.get(str(owner))
        if lock is None:
            lock = threading.RLock()
            _OWNER_LOCKS[str(owner)] = lock
        return lock


def require_live_owner(owner):
    import beta_security
    if beta_security.enabled() and str(owner).startswith("u:"):
        import db
        if not db.user_exists(int(str(owner)[2:])): raise ValueError("Account was deleted.")


def save(kind, title, payload, owner="local"):
    with owner_guard(owner):
        require_live_owner(owner)
        return _save(kind, title, payload, owner)


def _save(kind, title, payload, owner="local"):
    created = time.time()
    rid = f"{int(created * 1000)}-{uuid.uuid4().hex}-{kind}"
    if os.path.basename(rid) != rid:
        raise ValueError("kind must not contain path separators")
    stable_payload = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    execution_keys = ("circuit", "params", "shots", "noise", "readout", "noise_mode", "sampling", "seed", "backend",
                      "hardware", "transpilation", "question", "mode", "workflow", "models", "plan",
                      "experiments", "sources")
    execution_config = {key: payload[key] for key in execution_keys if key in payload}
    _atomic_json(os.path.join(ROOT, rid + ".json"),
                 dict(id=rid, kind=kind, title=title, created=created, owner=str(owner), payload=payload,
                      provenance=dict(schema_version=3, persisted_environment=_environment(),
                                      artifact_sha256=hashlib.sha256(stable_payload.encode("utf-8")).hexdigest(),
                                      execution_config=execution_config,
                                      seed=payload.get("seed", (payload.get("params") or {}).get("seed")),
                                      run_kind=kind)))
    return rid
def get(rid, owner=None):
    record = _read_json(os.path.join(ROOT, os.path.basename(rid) + ".json"))
    if record and owner is not None and record.get("owner") != str(owner): return None
    return record
def listing(limit=60, owner=None):
    out = []
    for f in glob.glob(os.path.join(ROOT, "*.json")):
        try:
            d = _read_json(f)
            if "id" in d and (owner is None or d.get("owner") == str(owner)):
                out.append(dict(id=d["id"], kind=d["kind"], title=d["title"], created=d["created"]))
        except Exception: pass
    return sorted(out, key=lambda d: (d["created"], d["id"]), reverse=True)[:limit]
def compare(ids, owner=None):
    runs = [r for r in (get(i, owner) for i in ids) if r]; rows = []
    for r in runs:
        p = r["payload"]; m = {}
        if r["kind"] == "experiment": m = dict(p.get("params", {}), summary=p.get("summary"), final=(p["series"][0]["y"][-1] if p.get("series") and p["series"][0].get("y") else None))
        elif r["kind"] == "research":
            experiments = p.get("experiments") or []
            m = {"experiment count": len(experiments)}
            counts = {}
            for exp in experiments:
                kind = exp.get("kind", "experiment")
                counts[kind] = counts.get(kind, 0) + 1
                prefix = f"{kind} {counts[kind]}"
                m[prefix + " parameters"] = exp.get("params", {})
                for key, value in (exp.get("summary") or {}).items():
                    if isinstance(value, (int, float)) and not isinstance(value, bool):
                        m[prefix + " " + key] = value
        elif r["kind"] == "reproduce": m = dict(verdict=p.get("verdict"), claim=(p.get("spec") or {}).get("claim"), measured=p.get("measured"))
        elif r["kind"] == "circuit": m = dict(gates=len(p.get("circuit", {}).get("gates", [])), depth=p.get("stats", {}).get("depth"), cx=p.get("stats", {}).get("cx"))
        elif r["kind"] == "optimize": m = dict(before_cx=p["before"]["cx"], after_cx=p["after"]["cx"], equivalent=p["equivalent"])
        rows.append(dict(id=r["id"], kind=r["kind"], title=r["title"], metrics=m, series=p.get("series")))
    keys = sorted({k for r in rows for k in r["metrics"]})
    return dict(runs=rows, keys=keys)

def replay_experiment(rid, owner=None):
    """Rerun a saved built-in experiment and compare its computed result.

    This is deliberately limited to the local deterministic experiment catalog;
    it never calls an LLM or submits work to quantum hardware.
    """
    record = get(rid, owner)
    if not record or record.get("kind") != "experiment":
        return None
    payload = record.get("payload") or {}
    kind = payload.get("kind")
    params = payload.get("params")
    if not isinstance(kind, str) or not isinstance(params, dict):
        raise ValueError("saved run is missing its experiment kind or parameters")
    import experiments
    replayed = experiments.run(kind, params)
    # Exclude volatile identifiers/metadata if older or newer experiment
    # implementations add them; the scientific result remains the comparison.
    stable = lambda value: json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    saved_result = {key: value for key, value in payload.items() if key != "run_id"}
    saved_digest = hashlib.sha256(stable(saved_result).encode("utf-8")).hexdigest()
    replay_digest = hashlib.sha256(stable(replayed).encode("utf-8")).hexdigest()
    current = _environment()
    original = (record.get("provenance") or {}).get("persisted_environment") or {}
    return dict(run_id=rid, experiment=kind, params=params, seed=replayed.get("seed", params.get("seed")),
                exact_match=saved_digest == replay_digest, saved_result_sha256=saved_digest,
                replay_result_sha256=replay_digest, saved_environment=original, replay_environment=current,
                environment_changes={key: {"saved": original.get(key), "current": current.get(key)}
                                     for key in sorted(set(original) | set(current))
                                     if original.get(key) != current.get(key)},
                replayed_result=replayed,
                scope="local built-in simulator replay; not hardware execution or independent scientific validation")

def _cell(kind, src): return {"cell_type": kind, "metadata": {}, "source": src.splitlines(True), **({"outputs": [], "execution_count": None} if kind == "code" else {})}

_CIRCUIT_REPLAY = '''
# Exact ideal statevector; qubit 0 is the leftmost bit. No shot/noise replay.
import math
G1 = {
    'h': np.array([[1, 1], [1, -1]]) / math.sqrt(2),
    'x': np.array([[0, 1], [1, 0]]),
    'y': np.array([[0, -1j], [1j, 0]]),
    'z': np.diag([1, -1]), 's': np.diag([1, 1j]),
    't': np.diag([1, np.exp(1j * math.pi / 4)]),
    'sdg': np.diag([1, -1j]),
    'tdg': np.diag([1, np.exp(-1j * math.pi / 4)]), 'id': np.eye(2),
}
CCX = np.eye(8); CCX[[6, 7]] = CCX[[7, 6]]
FIXED = {'cx': np.eye(4)[[0, 1, 3, 2]], 'cz': np.diag([1, 1, 1, -1]),
         'swap': np.eye(4)[[0, 2, 1, 3]], 'ccx': CCX,
         'ccz': np.diag([1] * 7 + [-1])}
def apply(psi, U, qs, n):
    k = len(qs)
    tensor = np.tensordot(U.reshape([2] * (2*k)), psi.reshape([2] * n),
                         axes=(list(range(k, 2*k)), qs))
    return np.moveaxis(tensor, list(range(k)), qs).reshape(-1)
def apply_gate(psi, gate, n):
    name, qs = gate['g'].lower(), gate['q']
    if name in G1:
        U = G1[name]
    elif name in FIXED:
        U = FIXED[name]
    elif name in ('rx', 'ry', 'rz', 'cp'):
        theta = gate['theta']; c, s = math.cos(theta/2), math.sin(theta/2)
        U = {'rx': np.array([[c, -1j*s], [-1j*s, c]]),
             'ry': np.array([[c, -s], [s, c]]),
             'rz': np.diag([np.exp(-1j*theta/2), np.exp(1j*theta/2)]),
             'cp': np.diag([1, 1, 1, np.exp(1j*theta)])}[name]
    elif name == 'mcz':
        tensor = psi.reshape([2] * n).copy(); index = [slice(None)] * n
        for q in qs: index[q] = 1
        tensor[tuple(index)] *= -1
        return tensor.reshape(-1)
    else:
        raise ValueError('Unsupported gate: ' + name)
    return apply(psi, U, qs, n)
psi = np.zeros(2**circuit['n'], dtype=complex); psi[0] = 1
for gate in circuit['gates']:
    psi = apply_gate(psi, gate, circuit['n'])
probabilities = np.abs(psi)**2
print(probabilities)
'''

def _json_code(value):
    # JSON booleans/null and arbitrary strings must remain data, not Python code.
    return "json.loads(" + repr(json.dumps(value)) + ")"

def notebook(rid, owner=None):
    r = get(rid, owner)
    if not r: return None
    p, c = r["payload"], []
    seed_source = "payload.seed" if "seed" in p else "payload.params.seed" if "seed" in (p.get("params") or {}) else None
    seed = p.get("seed") if "seed" in p else (p.get("params") or {}).get("seed")
    env = dict(_environment(), environment_scope="notebook export", run_id=r["id"],
               created=r["created"], exported_at=time.time(),
               saved_provenance=r.get("provenance"), seed=seed, seed_source=seed_source)
    c.append(_cell("markdown", f"# {r['title']}\n\nExported from Qubit Research. Code runs offline with NumPy. "
                   "Only included circuits are recomputed as ideal statevectors; saved measurements and reports are not rerun. "
                   "Environment versions below describe export time; saved provenance, when available, describes persistence time.\n\n"
                   f"**Provenance**: `{json.dumps(env)}`\n"))
    c.append(_cell("code", "import numpy as np, json\nSEED = " + repr(seed) +
                   "\n# Recorded seed only; None means absent or explicitly unseeded.\n"
                   "# Ideal statevector replay is deterministic and uses no random seed.\n"))
    if r["kind"] == "experiment" or p.get("params"):
        c.append(_cell("markdown", "## Saved experiment data replay\nThese cells replay saved data only; "
                       "they do not rerun the experiment, sweep, optimizer, or stochastic sampling. "
                       "A recorded seed does not establish reproducibility of those computations.\n\n"
                       f"### Parameters\n```json\n{json.dumps(p.get('params', {}), indent=1)}\n```\n\n{p.get('summary', '')}"))
        c.append(_cell("code", "saved_series = " + _json_code(p.get("series", [])) +
                       "\nfor series in saved_series:\n    print(series.get('label', ''), list(zip(series['x'], series['y']))[:8])"))
    if p.get("circuit"):
        c.append(_cell("markdown", "## Circuit"))
        c.append(_cell("code", "circuit = " + _json_code(p["circuit"]) + "\n" + _CIRCUIT_REPLAY))
    if p.get("answer"):
        c.append(_cell("markdown", "## Report\n" + p["answer"]))
        for m in p.get("maths_checks", []): c.append(_cell("markdown", f"- {'PASS' if m.get('ok') else 'FAIL' if m.get('ok') is False else 'n/a'}: {m.get('statement')}"))
    c.append(_cell("markdown", "## Raw result\n```json\n" + json.dumps({k: v for k, v in p.items() if k not in ("answer",)}, default=str)[:6000] + "\n```"))
    return {"cells": c, "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}, "qra": env}, "nbformat": 4, "nbformat_minor": 5}

# ---------------- PDF report ----------------
def _md_html(t):
    import html, re
    out, lst = [], False
    for ln in (t or "").splitlines():
        e = html.escape(ln)
        e = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", e); e = re.sub(r"`([^`]+)`", r"<code>\1</code>", e)
        e = re.sub(r"\$\$?([^$]+)\$\$?", r"<i><code>\1</code></i>", e)
        if re.match(r"^\s*[-*] ", ln) or re.match(r"^\s*\d+\. ", ln):
            if not lst: out.append("<ul>"); lst = True
            out.append("<li>" + re.sub(r"^\s*([-*]|\d+\.) ", "", e) + "</li>"); continue
        if lst: out.append("</ul>"); lst = False
        m = re.match(r"^(#{1,4}) (.*)", e)
        if m: out.append(f"<h{min(len(m.group(1)) + 1, 4)}>{m.group(2)}</h{min(len(m.group(1)) + 1, 4)}>")
        elif e.strip(): out.append("<p>" + e + "</p>")
    if lst: out.append("</ul>")
    return "\n".join(out)

def report_pdf(rid, owner=None):
    import fitz, html
    r = get(rid, owner)
    if not r: return None
    p = r["payload"]; body = p.get("answer") or p.get("report") or p.get("summary") or ""
    if isinstance(body, dict): body = json.dumps(body, indent=1)
    srcs = "".join(f"<li>[{s.get('n')}] {html.escape(s.get('title',''))} <i>{html.escape(', '.join(s.get('authors') or [])[:80])} {s.get('year') or ''}</i> {html.escape(s.get('url',''))}</li>" for s in p.get("sources", []))
    chk = "".join(f"<li>{'PASS' if m.get('ok') else 'FAIL' if m.get('ok') is False else 'n/a'}: {html.escape(m.get('statement',''))} ({html.escape(m.get('method',''))})</li>" for m in p.get("maths_checks", []))
    env = f"Run {rid} | {time.strftime('%Y-%m-%d %H:%M', time.localtime(r['created']))} | python {sys.version.split()[0]} | numpy {np.__version__}"
    doc = f"""<html><body style="font-family:sans-serif;font-size:10pt"><h1>{html.escape(r['title'])}</h1><p><i>{env}</i></p>
    {'<p><b>Citations verified:</b> ' + ('yes' if p.get('verified') else 'not fully') + '</p>' if 'verified' in p else ''}{_md_html(body)}
    {('<h2>Sources</h2><ul>' + srcs + '</ul>') if srcs else ''}{('<h2>Computed checks</h2><ul>' + chk + '</ul>') if chk else ''}
    <p><i>Simulation results come from a classical simulator, not quantum hardware.</i></p></body></html>"""
    buf = io.BytesIO(); w = fitz.DocumentWriter(buf); story = fitz.Story(doc); mediabox = fitz.paper_rect("a4"); where = mediabox + (50, 50, -50, -50)
    more = True
    while more:
        dev = w.begin_page(mediabox); more, _ = story.place(where); story.draw(dev); w.end_page()
    w.close(); return buf.getvalue()


# ---------------- share links ----------------
SHARES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "runs", "shares.json")
def share(rid, owner=None):
    """Create (or reuse) an unguessable read-only link token for a saved run. Anyone with the link can read it."""
    import secrets
    with _SHARE_LOCK:
        if not get(rid, owner): return None
        m = _read_json(SHARES, {})
        for t, r in m.items():
            if r == rid and get(r, owner): return t
        t = secrets.token_urlsafe(9)
        while t in m: t = secrets.token_urlsafe(9)
        m[t] = rid
        _atomic_json(SHARES, m)
        return t
def shared(token):
    with _SHARE_LOCK:
        m = _read_json(SHARES, {})
        return get(m[token]) if token in m else None
def unshare(rid, owner=None):
    with _SHARE_LOCK:
        m = _read_json(SHARES, {})
        if not get(rid, owner): return False
        _atomic_json(SHARES, {t: r for t, r in m.items() if r != rid})
        return True
def share_html(r):
    import html
    p = r["payload"]; body = p.get("answer") or p.get("report") or ""
    srcs = "".join(f'<li>[{s.get("n")}] {html.escape(s.get("title",""))} <small>{html.escape(", ".join(s.get("authors") or [])[:80])} {s.get("year") or ""}</small></li>' for s in p.get("sources", []))
    chk = "".join(f"<li>{'PASS' if m.get('ok') else 'FAIL' if m.get('ok') is False else 'n/a'}: {html.escape(m.get('statement',''))}</li>" for m in p.get("maths_checks", []))
    return f"""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>{html.escape(r['title'])}</title>
<style>body{{font:16px/1.65 -apple-system,Inter,sans-serif;max-width:760px;margin:40px auto;padding:0 20px;color:#17181c}}small{{color:#767988}}h1{{font-size:24px}}li{{margin:4px 0}}.b{{background:#f4f4f7;border-radius:10px;padding:10px 14px;font-size:13px;color:#555}}</style>
<h1>{html.escape(r['title'])}</h1><p class=b>Shared from Qubit Research, read-only. {'Citations verified.' if p.get('verified') else 'Citations not fully verified.' if 'verified' in p else ''} Simulation results come from a classical simulator, not quantum hardware.</p>
<div>{_md_html(body)}</div>{('<h2>Sources</h2><ul>' + srcs + '</ul>') if srcs else ''}{('<h2>Computed checks</h2><ul>' + chk + '</ul>') if chk else ''}"""


def delete_owner(owner):
    """Remove only persisted run artifacts belonging to this owner."""
    removed = 0
    with _SHARE_LOCK:
        shares = _read_json(SHARES, {})
        owned_ids = {r["id"] for r in listing(limit=10**9, owner=owner)}
        if shares: _atomic_json(SHARES, {t: r for t, r in shares.items() if r not in owned_ids})
    for item in listing(limit=10**9, owner=owner):
        path = os.path.join(ROOT, item["id"] + ".json")
        try: os.remove(path); removed += 1
        except FileNotFoundError: pass
    return removed


def expire_owner(owner, cutoff):
    for item in listing(limit=10**9, owner=owner):
        if item["created"] < cutoff:
            unshare(item["id"], owner)
            try: os.remove(os.path.join(ROOT, item["id"] + ".json"))
            except FileNotFoundError: pass
