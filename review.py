"""Paper review: wraps the research-viewer team's rule-based engines (qcompare = claim ledger, qpaper = revised IEEE-style PDF).
No model decides a verdict; every finding carries a verbatim quote and page. Libraries: 'demo' is SYNTHETIC placeholder sources used to show the format;
'arxiv' is 20 real arXiv abstracts (abstract-level evidence only)."""
import os, hashlib, shutil, re
HERE = os.path.dirname(os.path.abspath(__file__)); DATA = os.path.join(HERE, "review_data"); OUT = os.path.join(HERE, "runs", "review")
LIBS = {"demo": (os.path.join(DATA, "demo_library"), "Demo library (synthetic placeholder sources)"), "arxiv": (os.path.join(DATA, "quantum_papers.csv"), "20 real arXiv quantum papers (abstract-level evidence)")}
SAMPLES = {"demo": os.path.join(DATA, "demo_paper.txt"), "real": os.path.join(DATA, "real_paper_demo.txt")}
def libraries(): return [dict(id=k, name=v[1], synthetic=(k == "demo")) for k, v in LIBS.items()]

import csv, json, time
def write_dataset(rows, owner="local"):
    """rows: [{title, authors(list|str), abstract, year, url, id}] -> a CSV library the claim engine can read. Returns (path, key)."""
    key = hashlib.sha1(json.dumps([(x.get("title"), x.get("abstract", "")[:80]) for x in rows], sort_keys=True).encode()).hexdigest()[:10]
    d = os.path.join(OUT, owner_key(owner), "libs"); os.makedirs(d, exist_ok=True); p = os.path.join(d, key + ".csv")
    if not os.path.exists(p):
        with open(p, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh); w.writerow(["paper_id", "title", "authors", "abstract", "published", "url", "doi", "categories", "journal"])
            for i, x in enumerate(rows):
                au = x.get("authors") or []; au = "; ".join(au) if isinstance(au, list) else str(au)
                w.writerow([x.get("id") or f"src{i}", x["title"], au, (x.get("abstract") or "")[:3000], f"{x.get('year') or 2000}-01-01", x.get("url", ""), "", "quant-ph", x.get("venue", "")])
    return p, key

def auto_rows(text, n=14):
    """Build a library for any paper by searching for its topic (arXiv, OpenAlex, Semantic Scholar, web fallback)."""
    import tools
    lines = [l.strip() for l in text.splitlines() if l.strip()]; title = lines[0][:160] if lines else ""
    body = " ".join(lines[1:40])[:1200]
    qs = list(dict.fromkeys([tools.to_query(title), tools.to_query(body[:300]), tools.to_query(" ".join(body.split()[40:80]))]))[:3]
    res, errs = tools.search_all(qs, per=6)
    rows = tools.dedupe_rank(res, title + " " + body[:300], k=n) if res else []
    if len(rows) < 3: raise ValueError("Could not find enough related papers to build a library (" + ("; ".join(errs)[:120] or "no results") + "). Try the 20-paper arXiv library or upload a bigger topic.")
    return rows

def _ledger(path, libpath):
    from qcompare.compare import compare_document
    from qcompare.library import load_library
    from qcompare.parse import load_document
    return compare_document(load_document(path), load_library(libpath), engine="lexical")

def owner_key(owner): return hashlib.sha256(str(owner or "local").encode()).hexdigest()[:24]

def run(path, lib="arxiv", name=None, rows=None, owner="local"):
    import store
    with store.owner_guard(owner):
        store.require_live_owner(owner)
        return _run(path, lib, name, rows, owner)


def _run(path, lib="arxiv", name=None, rows=None, owner="local"):
    """lib: 'demo' | 'arxiv' | 'auto' (search for the paper's topic) | 'rows' (use the given retrieved papers)."""
    if lib in ("auto", "rows"):
        if lib == "auto":
            txt = open(path, encoding="utf-8", errors="ignore").read() if path.endswith((".txt", ".md")) else _pdf_text(path); rows = auto_rows(txt)
        libpath, key = write_dataset(rows, owner); libname = f"{len(rows)} papers " + ("found for this paper's topic" if lib == "auto" else "from your research run"); lib = "c" + key
    elif lib in LIBS: libpath, libname = LIBS[lib]
    else: raise ValueError("unknown library")
    led = _ledger(path, libpath); rid = led.report_id + "-" + lib; d = os.path.join(OUT, owner_key(owner), rid); os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "library.txt"), "w", encoding="utf-8") as handle: handle.write(libpath)
    ext = os.path.splitext(path)[1].lower() or ".txt"; shutil.copyfile(path, os.path.join(d, "paper" + ext))
    from qcompare.render import write_outputs
    write_outputs(led, d)
    f = []
    for x in led.findings:
        c = x.claim; ev = [dict(source=e.source_title, tier=e.tier.value, section=e.section, page=e.page, quote=e.quote, relation=e.relation, reason=e.reason) for e in x.evidence[:2]]
        f.append(dict(id=c.id, text=c.text, page=c.page, section=c.section, verdict=x.verdict.value, severity=x.severity.value, integrity=x.integrity.value, confidence=round(x.confidence, 2), reason=x.reason, fix=x.fix, evidence=ev))
    return dict(report_id=rid, owner_key=owner_key(owner), title=led.paper_title, library=lib, library_name=libname, synthetic_library=(lib == "demo"), engine=led.engine, counts=led.counts(), integrity=led.integrity_counts(), coverage=led.coverage(),
                anchors=[dict(id=a.id, title=a.title, year=a.year, venue=a.venue, tier=a.tier.value, verified=a.verified) for a in led.anchors], warnings=list(led.warnings), findings=f)

def _dir(rid, owner="local"):
    rid = re.sub(r"[^\w\-]", "", rid); d = os.path.join(OUT, owner_key(owner), rid)
    if not os.path.isdir(d): raise FileNotFoundError(rid)
    return rid, d

def revised_pdf(rid, owner="local"):
    rid, d = _dir(rid, owner); target = os.path.join(d, "revised", "paper.pdf")
    if not os.path.exists(target):
        from qpaper.pipeline import produce_paper
        src = next(os.path.join(d, p) for p in os.listdir(d) if p.startswith("paper."))
        produce_paper(src, open(os.path.join(d, "library.txt")).read(), os.path.join(d, "revised"), engine="lexical")
    return target

def review_html(rid, owner="local"):
    rid, d = _dir(rid, owner); return os.path.join(d, "review.html")

def _pdf_text(path):
    from pypdf import PdfReader
    return "\n".join((p.extract_text() or "") for p in PdfReader(path).pages)

def self_review(answer, rows, owner="local"):
    """Skill used by the research agent on its own draft: which sentences are supported by the papers it actually retrieved?"""
    import tempfile
    if not rows or len(answer.split()) < 40: return None
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as fh: fh.write("Agent answer\n\n" + answer); tmp = fh.name
    try: r = run(tmp, "rows", rows=rows, owner=owner)
    finally: os.unlink(tmp)
    bad = [dict(text=f["text"][:220], verdict=f["verdict"], reason=f["reason"]) for f in r["findings"] if f["verdict"] in ("contradicted", "partially_supported", "unverifiable", "needs_source")]
    return dict(report_id=r["report_id"], counts=r["counts"], claims=r["coverage"]["claims"], flagged=bad[:6])
