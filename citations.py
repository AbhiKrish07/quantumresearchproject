"""Citation interchange: export a run's sources as BibTeX / RIS / CSL-JSON (Zotero, Mendeley, EndNote, Pandoc read these),
import BibTeX / RIS / CSL-JSON / a Zotero library, and verify each reference against independent indexes (Crossref, OpenAlex, Semantic Scholar).
Pure functions plus thin network calls; network failures degrade to 'unverified', never to a false 'verified'."""
from __future__ import annotations
import re, json, os, time, unicodedata
import httpx

UA = {"User-Agent": "QubitResearch/1.0 (research assistant; citation check)"}
_ascii = lambda s: unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
def norm_title(t): return re.sub(r"[^a-z0-9]+", " ", _ascii(t).lower()).strip()
def _last(a): a = (a or "").strip(); return a.split(",")[0].strip() if "," in a else (a.split()[-1] if a.split() else "")

def normalize(p: dict) -> dict:
    """Any source dict (agent registry, Zotero, CSL) -> {title, authors[], year, venue, doi, arxiv, url}."""
    doi = (p.get("doi") or p.get("DOI") or "").strip().lower().replace("https://doi.org/", "")
    url = p.get("url") or p.get("URL") or ""; arxiv = p.get("arxiv") or ""
    m = re.search(r"arxiv\.org/abs/([\w.\-/]+)", url or ""); arxiv = arxiv or (m.group(1) if m else "")
    if not doi:
        m = re.search(r"doi\.org/(10\.\S+)", url or ""); doi = m.group(1).lower() if m else ""
    au = p.get("authors") or []
    if au and isinstance(au[0], dict): au = [(" ".join(x for x in (a.get("given", ""), a.get("family", "")) if x)) or a.get("literal", "") for a in au]
    try: year = int(p.get("year") or 0)
    except Exception: year = 0
    return dict(title=re.sub(r"\s+", " ", p.get("title") or "").strip(), authors=[a for a in au if a], year=year, venue=p.get("venue") or p.get("container-title") or "", doi=doi, arxiv=arxiv, url=url)

def cite_key(p, used):
    base = (re.sub(r"[^A-Za-z]", "", _ascii(_last(p["authors"][0])) if p["authors"] else "anon") or "anon").lower() + (str(p["year"]) if p["year"] else "nd")
    k, i = base, 0
    while k in used: i += 1; k = base + chr(96 + i) if i < 27 else f"{base}{i}"
    used.add(k); return k

_BIB_ESC = {"&": r"\&", "%": r"\%", "#": r"\#", "_": r"\_"}
def _bib(s): return "".join(_BIB_ESC.get(c, c) for c in s or "")

def to_bibtex(sources) -> str:
    used, out = set(), []
    for s in sources:
        p = normalize(s); key = cite_key(p, used); f = []
        f.append(f"  title = {{{{{_bib(p['title'])}}}}}")
        if p["authors"]: f.append("  author = {" + " and ".join(_bib(a) for a in p["authors"]) + "}")
        if p["year"]: f.append(f"  year = {{{p['year']}}}")
        if p["venue"]: f.append(f"  journal = {{{_bib(p['venue'])}}}")
        if p["doi"]: f.append(f"  doi = {{{p['doi']}}}")
        if p["arxiv"]: f += [f"  eprint = {{{p['arxiv']}}}", "  archiveprefix = {arXiv}"]
        if p["url"]: f.append(f"  url = {{{p['url']}}}")
        out.append(f"@{'article' if p['venue'] and p['venue'].lower() != 'arxiv' else 'misc'}{{{key},\n" + ",\n".join(f) + "\n}")
    return "\n\n".join(out) + ("\n" if out else "")

def to_ris(sources) -> str:
    out = []
    for s in sources:
        p = normalize(s); L = ["TY  - " + ("JOUR" if p["venue"] and p["venue"].lower() != "arxiv" else "GEN"), "TI  - " + p["title"]]
        L += ["AU  - " + a for a in p["authors"]]
        if p["year"]: L.append(f"PY  - {p['year']}")
        if p["venue"]: L.append("JO  - " + p["venue"])
        if p["doi"]: L.append("DO  - " + p["doi"])
        if p["url"]: L.append("UR  - " + p["url"])
        out.append("\n".join(L + ["ER  - "]))
    return "\n".join(out) + ("\n" if out else "")

def to_csl(sources) -> list:
    used, out = set(), []
    for s in sources:
        p = normalize(s); a = []
        for n in p["authors"]:
            parts = n.split(); a.append({"family": parts[-1], "given": " ".join(parts[:-1])} if len(parts) > 1 else {"literal": n})
        d = {"id": cite_key(p, used), "type": "article-journal" if p["venue"] and p["venue"].lower() != "arxiv" else "article", "title": p["title"], "author": a}
        if p["year"]: d["issued"] = {"date-parts": [[p["year"]]]}
        if p["venue"]: d["container-title"] = p["venue"]
        if p["doi"]: d["DOI"] = p["doi"]
        if p["url"]: d["URL"] = p["url"]
        out.append(d)
    return out

def export(sources, fmt="bibtex"):
    fmt = (fmt or "bibtex").lower()
    if fmt in ("bibtex", "bib"): return to_bibtex(sources), "application/x-bibtex", "references.bib"
    if fmt == "ris": return to_ris(sources), "application/x-research-info-systems", "references.ris"
    if fmt in ("csl", "csl-json", "json"): return json.dumps(to_csl(sources), indent=1), "application/json", "references.json"
    raise ValueError("format must be bibtex, ris or csl-json")

# ------------------------------------------------------------------ import
def _bib_entries(text):
    for m in re.finditer(r"@(\w+)\s*\{\s*([^,\s]+)\s*,", text):
        i, depth, j = m.end(), 1, m.end()
        while j < len(text) and depth:
            depth += (text[j] == "{") - (text[j] == "}"); j += 1
        yield m.group(1).lower(), m.group(2), text[i:j - 1]
def _bib_fields(body):
    f = {}
    for m in re.finditer(r"(\w+)\s*=\s*", body):
        i = m.end()
        if i >= len(body): continue
        if body[i] == "{":
            d, j = 1, i + 1
            while j < len(body) and d: d += (body[j] == "{") - (body[j] == "}"); j += 1
            v = body[i + 1:j - 1]
        elif body[i] == '"':
            j = body.find('"', i + 1); v = body[i + 1:j if j > 0 else len(body)]
        else:
            v = re.match(r"[^,\s}]*", body[i:]).group(0)
        f.setdefault(m.group(1).lower(), re.sub(r"[{}]", "", re.sub(r"\s+", " ", v)).replace("\\&", "&").replace("\\%", "%").replace("\\_", "_").strip())
    return f
def parse_bibtex(text):
    out = []
    for kind, key, body in _bib_entries(text or ""):
        if kind in ("comment", "string", "preamble"): continue
        f = _bib_fields(body)
        au = [a.strip() for a in re.split(r"\s+and\s+", f.get("author", "")) if a.strip()]
        au = [(" ".join(reversed([x.strip() for x in a.split(",", 1)])) if "," in a else a) for a in au]
        out.append(normalize(dict(title=f.get("title", ""), authors=au, year=re.sub(r"\D", "", f.get("year", ""))[:4] or 0, venue=f.get("journal") or f.get("booktitle") or "",
                                  doi=f.get("doi", ""), arxiv=f.get("eprint", "") if "arxiv" in f.get("archiveprefix", f.get("eprinttype", "")).lower() else "", url=f.get("url", ""))))
    return out
def parse_ris(text):
    out, cur = [], None
    for ln in (text or "").splitlines():
        m = re.match(r"^([A-Z][A-Z0-9])  - ?(.*)$", ln)
        if not m: continue
        t, v = m.groups()
        if t == "TY": cur = dict(authors=[])
        elif t == "ER":
            if cur: out.append(normalize(cur)); cur = None
        elif cur is not None:
            if t in ("AU", "A1"): cur["authors"].append(" ".join(reversed([x.strip() for x in v.split(",", 1)])) if "," in v else v)
            elif t in ("TI", "T1"): cur["title"] = v
            elif t in ("PY", "Y1"): cur["year"] = re.sub(r"\D", "", v)[:4] or 0
            elif t in ("JO", "JF", "T2"): cur["venue"] = v
            elif t == "DO": cur["doi"] = v
            elif t == "UR": cur["url"] = v
    return out
def parse_csl(text):
    j = json.loads(text); j = j if isinstance(j, list) else j.get("items", [j])
    out = []
    for d in j:
        if not isinstance(d, dict): continue
        y = ((d.get("issued") or {}).get("date-parts") or [[0]])[0][0] if d.get("issued") else 0
        out.append(normalize(dict(title=d.get("title", ""), authors=d.get("author", []), year=y, venue=d.get("container-title", ""), doi=d.get("DOI", ""), url=d.get("URL", ""))))
    return out
def parse_any(text):
    t = (text or "").lstrip()
    if len(t) > 5_000_000: raise ValueError("file too large")
    if t[:1] in "[{": return parse_csl(t)
    if re.match(r"TY  - ", t): return parse_ris(t)
    if "@" in t: return parse_bibtex(t)
    raise ValueError("unrecognised format (expected BibTeX, RIS or CSL-JSON)")

def zotero_fetch(user_id, api_key, collection=None, limit=100, kind="users"):
    """Read a Zotero library over the public Web API v3 (read-only key). The key is used for this request only and never stored."""
    if kind not in ("users", "groups") or not re.fullmatch(r"\d{1,12}", str(user_id)): raise ValueError("bad Zotero id")
    if collection is not None and not re.fullmatch(r"[A-Z0-9]{8}", str(collection)): raise ValueError("bad collection key")
    base = f"https://api.zotero.org/{kind}/{user_id}" + (f"/collections/{collection}" if collection else "") + "/items/top"
    r = httpx.get(base, params={"format": "csljson", "limit": min(int(limit), 100)}, headers={**UA, "Zotero-API-Key": api_key, "Zotero-API-Version": "3"}, timeout=20)
    if r.status_code in (401, 403): raise PermissionError("Zotero rejected the key")
    r.raise_for_status(); return parse_csl(r.text)

# ------------------------------------------------------------------ verification
def _get(url, params=None, timeout=10):
    r = httpx.get(url, params=params, headers=UA, timeout=timeout)
    if r.status_code == 404: return None
    r.raise_for_status(); return r.json()
def _sim(a, b):
    A, B = set(norm_title(a).split()), set(norm_title(b).split())
    return len(A & B) / max(1, len(A | B))

def crossref_lookup(p):
    if p["doi"]:
        j = _get(f"https://api.crossref.org/works/{p['doi']}")
        w = j and j.get("message")
    else:
        j = _get("https://api.crossref.org/works", {"query.bibliographic": p["title"], "rows": 1}); items = ((j or {}).get("message") or {}).get("items") or []; w = items[0] if items else None
    if not w: return None
    title = (w.get("title") or [""])[0]
    retr = any((u.get("type") or "").lower() in ("retraction", "withdrawal", "removal") for u in w.get("update-to", []) or []) or any((r.get("type") or "").lower() == "retraction" for r in (w.get("relation", {}) or {}).get("is-retracted-by", []) if isinstance(r, dict))
    upd = [u for u in (w.get("update-to") or []) if isinstance(u, dict)]
    return dict(source="crossref", title=title, match=_sim(p["title"], title), doi=w.get("DOI", ""), retracted=bool(retr) or any((u.get("type") or "").lower() in ("retraction", "withdrawal") for u in upd), year=((w.get("issued") or {}).get("date-parts") or [[0]])[0][0] or 0)
def openalex_lookup(p):
    params = {"mailto": os.getenv("OPENALEX_MAILTO", "")} if os.getenv("OPENALEX_MAILTO") else {}
    if os.getenv("OPENALEX_API_KEY"): params["api_key"] = os.environ["OPENALEX_API_KEY"]
    if p["doi"]: j = _get("https://api.openalex.org/works/doi:" + p["doi"], params); w = j
    else:
        j = _get("https://api.openalex.org/works", {**params, "search": p["title"], "per-page": 1}); res = (j or {}).get("results") or []; w = res[0] if res else None
    if not w: return None
    return dict(source="openalex", title=w.get("title") or w.get("display_name") or "", match=_sim(p["title"], w.get("title") or ""), doi=(w.get("doi") or "").replace("https://doi.org/", ""), retracted=bool(w.get("is_retracted")), year=w.get("publication_year") or 0)
def s2_lookup(p):
    h = dict(UA)
    if os.getenv("S2_API_KEY"): h["x-api-key"] = os.environ["S2_API_KEY"]
    if p["arxiv"]: key = "ARXIV:" + p["arxiv"]
    elif p["doi"]: key = "DOI:" + p["doi"]
    else:
        r = httpx.get("https://api.semanticscholar.org/graph/v1/paper/search", params={"query": p["title"], "limit": 1, "fields": "title,year,externalIds"}, headers=h, timeout=10)
        if r.status_code == 429: raise RuntimeError("rate limited")
        r.raise_for_status(); d = (r.json().get("data") or [None])[0]
        return d and dict(source="semanticscholar", title=d.get("title", ""), match=_sim(p["title"], d.get("title", "")), year=d.get("year") or 0, retracted=False)
    r = httpx.get(f"https://api.semanticscholar.org/graph/v1/paper/{key}", params={"fields": "title,year,externalIds"}, headers=h, timeout=10)
    if r.status_code == 404: return None
    if r.status_code == 429: raise RuntimeError("rate limited")
    r.raise_for_status(); d = r.json(); return dict(source="semanticscholar", title=d.get("title", ""), match=_sim(p["title"], d.get("title", "")), year=d.get("year") or 0, retracted=False)

LOOKUPS = [crossref_lookup, openalex_lookup, s2_lookup]
MATCH_OK = 0.8

def verify_one(src, lookups=None):
    """status: verified (>=2 independent indexes agree) | partial (1) | not_found | retracted. Retraction in ANY index wins. Errors are reported, never counted as a pass."""
    p = normalize(src); hits, miss, errs = [], [], []
    for fn in (lookups or LOOKUPS):
        try:
            r = fn(p)
            (hits if r and r["match"] >= MATCH_OK else miss).append(r or dict(source=fn.__name__.replace("_lookup", "")))
        except Exception as e: errs.append(f"{fn.__name__.replace('_lookup', '')}: {type(e).__name__}")
    agree = [h for h in hits if not p["year"] or not h.get("year") or abs(h["year"] - p["year"]) <= 1]
    retracted = any(h.get("retracted") for h in hits)
    status = "retracted" if retracted else "verified" if len(agree) >= 2 else "partial" if agree else "not_found" if not errs else "unchecked"
    return dict(title=p["title"], status=status, confirmed_by=[h["source"] for h in agree], retracted=retracted, errors=errs, doi=p["doi"] or next((h.get("doi") for h in hits if h.get("doi")), ""))

def verify(sources, lookups=None, limit=30):
    rows = [verify_one(s, lookups) for s in list(sources)[:limit]]; c = {}
    for r in rows: c[r["status"]] = c.get(r["status"], 0) + 1
    return dict(results=rows, summary=c, checked=len(rows), truncated=len(sources) > limit)
