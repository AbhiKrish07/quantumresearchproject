"""Retrieval tools: arXiv + OpenAlex search, ar5iv equation extraction."""
from __future__ import annotations
import re, html, httpx, xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

UA = {"User-Agent": "qra-research-agent/0.1"}
NS = {"a": "http://www.w3.org/2005/Atom"}

import time, threading, json, hashlib, os
_arx_lock = threading.Lock(); _arx_last = [0.0]
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache"); os.makedirs(CACHE, exist_ok=True)

def _get(url, params, timeout=12, throttle=False, tries=2):
    """GET with disk cache, retry/backoff on 429/5xx; arXiv calls serialized >=3s apart per its API terms."""
    ck = os.path.join(CACHE, hashlib.md5((url + json.dumps(params, sort_keys=True)).encode()).hexdigest())
    if os.path.exists(ck): return open(ck).read()
    for i in range(tries):
        if throttle:
            with _arx_lock:
                time.sleep(max(0, 3.0 - (time.time() - _arx_last[0]))); _arx_last[0] = time.time()
                r = httpx.get(url, headers=UA, timeout=timeout, follow_redirects=True, params=params)
        else: r = httpx.get(url, headers=UA, timeout=timeout, follow_redirects=True, params=params)
        if r.status_code in (429, 500, 502, 503):
            if i < tries - 1: time.sleep(1.2 * (i + 1))
            continue
        r.raise_for_status(); open(ck, "w").write(r.text); return r.text
    raise RuntimeError(f"{url} -> {r.status_code} after {tries} tries")

def _clean(s): return re.sub(r"\s+", " ", html.unescape(s or "")).strip()

_arx_down = [0.0]   # circuit breaker: arXiv's API is often slow; after a failure skip it for 3 minutes (OpenAlex also indexes arXiv preprints)
def search_arxiv(q, n=6):
    if time.time() < _arx_down[0]: raise RuntimeError("arXiv temporarily skipped (recent timeout)")
    try: txt = _get("https://export.arxiv.org/api/query", {"search_query": f"all:{q}", "max_results": n, "sortBy": "relevance"}, timeout=6, throttle=True, tries=1)
    except Exception: _arx_down[0] = time.time() + 180; raise
    out = []
    for e in ET.fromstring(txt).findall("a:entry", NS):
        aid = re.sub(r"v\d+$", "", e.findtext("a:id", "", NS).rsplit("/abs/", 1)[-1])
        out.append(dict(source="arxiv", id=aid, title=_clean(e.findtext("a:title", "", NS)),
                        authors=[_clean(a.findtext("a:name", "", NS)) for a in e.findall("a:author", NS)][:6],
                        year=int(e.findtext("a:published", "0000", NS)[:4]), abstract=_clean(e.findtext("a:summary", "", NS)),
                        url=f"https://arxiv.org/abs/{aid}", venue="arXiv", citations=None))
    return out

_oa_down = [0.0]
def search_openalex(q, n=6, classic=False):
    if time.time() < _oa_down[0]: raise RuntimeError("OpenAlex skipped (quota/rate limit)")
    try: return _search_openalex(q, n, classic)
    except Exception as e:
        if "429" in str(e): _oa_down[0] = time.time() + 600      # quota is per day; do not hammer it
        raise

def _search_openalex(q, n=6, classic=False):
    """classic=True re-sorts the relevant pool by citation count, which surfaces the foundational papers a newest-first ranking misses."""
    flt = "type:article|preprint" + (",cited_by_count:>150" if classic else "")
    params = {"search": q, "per-page": n, "filter": flt, "sort": "cited_by_count:desc" if classic else "relevance_score:desc"}
    if os.getenv("OPENALEX_API_KEY"): params["api_key"] = os.environ["OPENALEX_API_KEY"]      # optional: higher rate limit
    if os.getenv("OPENALEX_MAILTO"): params["mailto"] = os.environ["OPENALEX_MAILTO"]          # optional: OpenAlex 'polite pool'
    txt = _get("https://api.openalex.org/works", params)
    out = []
    for w in json.loads(txt).get("results", []):
        inv = w.get("abstract_inverted_index") or {}
        words = sorted((p, t) for t, ps in inv.items() for p in ps)
        doi = w.get("doi") or ""
        loc = (w.get("primary_location") or {}).get("source") or {}
        out.append(dict(source="openalex", id=(doi.replace("https://doi.org/", "") or w["id"]), title=_clean(w.get("title")),
                        authors=[a["author"]["display_name"] for a in w.get("authorships", [])][:6], year=w.get("publication_year") or 0,
                        abstract=" ".join(t for _, t in words), url=doi or w["id"], venue=loc.get("display_name") or "",
                        citations=w.get("cited_by_count")))
    return out

_web_down = [0.0]
def search_web(q, n=5):
    """Scraper fallback: web search restricted to arxiv.org, then arXiv abstract pages. Independent of every paper API quota."""
    if time.time() < _web_down[0]: raise RuntimeError("web paper search paused")
    import websearch
    try: return websearch.search_web_papers(q, n)
    except Exception: _web_down[0] = time.time() + 120; raise

def search_openalex_classic(q, n=4): return search_openalex(q, n, classic=True)

_s2_down = [0.0]
def search_s2(q, n=6):
    """Semantic Scholar: third independent source, so a rate limit on one index does not leave the agent without papers."""
    if time.time() < _s2_down[0]: raise RuntimeError("Semantic Scholar skipped (recent rate limit)")
    try:
        h = dict(UA); 
        if os.getenv("S2_API_KEY"): h["x-api-key"] = os.environ["S2_API_KEY"]
        ck = os.path.join(CACHE, hashlib.md5(("s2" + q + str(n)).encode()).hexdigest())
        if os.path.exists(ck): j = json.load(open(ck))
        else:
            r = httpx.get("https://api.semanticscholar.org/graph/v1/paper/search", params={"query": q, "limit": n, "fields": "title,abstract,year,authors,citationCount,externalIds,venue,url"}, headers=h, timeout=8)
            if r.status_code == 429: raise RuntimeError("Semantic Scholar 429")
            r.raise_for_status(); j = r.json(); json.dump(j, open(ck, "w"))
    except Exception: _s2_down[0] = time.time() + 120; raise
    out = []
    for w in j.get("data", []):
        ex = w.get("externalIds") or {}; aid = ex.get("ArXiv"); doi = ex.get("DOI")
        out.append(dict(source="arxiv" if aid else "s2", id=aid or doi or w["paperId"], title=_clean(w.get("title")), authors=[a["name"] for a in w.get("authors", [])][:6], year=w.get("year") or 0,
                        abstract=_clean(w.get("abstract")), url=(f"https://arxiv.org/abs/{aid}" if aid else (f"https://doi.org/{doi}" if doi else w.get("url", ""))), venue=w.get("venue") or ("arXiv" if aid else ""), citations=w.get("citationCount")))
    return out

def search_all(queries, per=6, arxiv=True):
    jobs = [(f, q) for q in queries for f in ((search_arxiv, search_openalex, search_openalex_classic, search_s2, search_web) if arxiv else (search_openalex, search_openalex_classic, search_s2, search_web))]
    res, errs = [], []
    def run(j):
        try: return j[0](j[1], per)
        except Exception as e: errs.append(f"{j[0].__name__}({j[1]!r}): {e}"); return []
    from concurrent.futures import wait
    ex = ThreadPoolExecutor(6); futs = [ex.submit(run, j) for j in jobs]
    done, late = wait(futs, timeout=9)           # hard time budget: a slow source never stalls the whole run
    for f in done: res += f.result()
    if late: errs.append(f"{len(late)} search(es) timed out and were skipped")
    ex.shutdown(wait=False, cancel_futures=True)
    return res, errs

def _norm(t): return re.sub(r"[^a-z0-9]", "", t.lower())

_STOP = set("why how what which when where who does do did is are was were can could should would the a an of in on for to and or with that this these those it its be been being as at by from about into than then there their they them you your we our i me my not no yes please explain tell show give describe need needs".split())
def to_query(q):
    """Question -> keyword query; engines match keywords far better than sentences. Always anchored to quantum."""
    w = [x for x in re.findall(r"[A-Za-z][A-Za-z\-]+|\d+", q) if x.lower() not in _STOP][:9]
    s = " ".join(w)
    return s if re.search(r"quantum|qubit", s, re.I) else "quantum " + s

RELEVANCE_MIN = 0.6     # calibrated: on-topic papers score ~0.7, off-topic ~0.3-0.55
QUANT_RE = re.compile(r"quantum|qubit|qutrit|grover|shor|variational|entangle|hamiltonian|superposition|unitary|bloch|hadamard|ansatz|vqe|qaoa|nisq|photon|spin", re.I)
def bm25_scores(query, docs, k1=1.4, b=.75):
    """Lexical half of hybrid retrieval. Exact acronyms and names ('SOGRAND', 'Tanner') that dense embeddings blur are decided here."""
    import math
    tok = lambda s: re.findall(r"[a-z0-9]{2,}", s.lower())
    D = [tok(d) for d in docs]; N = len(D) or 1; avg = sum(map(len, D)) / N or 1; q = [w for w in dict.fromkeys(tok(query)) if w not in _STOP]
    df = {w: sum(1 for d in D if w in d) for w in q}; out = []
    for d in D:
        s = 0.0; L = len(d)
        for w in q:
            f = d.count(w)
            if f: s += math.log(1 + (N - df[w] + .5) / (df[w] + .5)) * f * (k1 + 1) / (f + k1 * (1 - b + b * L / avg))
        out.append(s)
    return out

def dedupe_rank(papers, question, k=8):
    papers = [p for p in papers if QUANT_RE.search((p.get("title") or "") + " " + (p.get("abstract") or ""))]    # domain gate: this is a quantum-computing tool
    seen = {}
    for p in papers:
        key = _norm(p["title"])
        if not key: continue
        if key in seen:  # merge: prefer arxiv id + citation counts
            o = seen[key]; o["citations"] = o["citations"] or p["citations"]
            if p["source"] == "arxiv": o.update(id=p["id"], url=p["url"], source="arxiv")
            o["abstract"] = o["abstract"] if len(o["abstract"]) >= len(p["abstract"]) else p["abstract"]
        else: seen[key] = dict(p)
    qt = set(re.findall(r"[a-z]{3,}", question.lower()))
    def score(p):
        text = set(re.findall(r"[a-z]{3,}", (p["title"] + " " + p["abstract"]).lower()))
        ov = len(qt & text) / (len(qt) or 1)
        import math
        return ov * 2 + math.log1p(p["citations"] or 0) * 0.15 + (0.2 if p["year"] >= 2018 else 0) + (0.3 if p["abstract"] else -1)
    vals = list(seen.values()); es = embed_scores(question, vals) if len(vals) > 1 else None
    names = [v for _, v in named_targets(question)]
    for p in vals: p["_named"] = sum(1 for n in names if n.lower() in (p["title"] + " " + p["abstract"] + " " + " ".join(p.get("authors") or [])).lower())
    if es:
        for p, e in zip(vals, es): p["_emb"] = e
        vals = [p for p in vals if p["_emb"] >= RELEVANCE_MIN or p["_named"]]      # relevance gate: an off-topic paper is worse than no paper; a paper that matches a NAME the user typed always passes
    bm = bm25_scores(question + " " + " ".join(names * 2), [p["title"] + " " + p["title"] + " " + p["abstract"] for p in vals]) if vals else []
    mx = max(bm) if bm and max(bm) > 0 else 1
    for p, s in zip(vals, bm): p["_bm"] = s / mx
    return sorted(vals, key=lambda p: score(p) + (3.0 * p.get("_emb", 0.0)) + 2.0 * p.get("_bm", 0) + 2.5 * min(2, p.get("_named", 0)), reverse=True)[:k]

def fetch_equations(arxiv_id, limit=8):
    """Pull LaTeX of display equations from ar5iv HTML (math alttext)."""
    try:
        r = httpx.get(f"https://ar5iv.labs.arxiv.org/html/{arxiv_id}", headers=UA, timeout=25, follow_redirects=True)
        if r.status_code != 200: return []
    except Exception: return []
    eqs = []
    for m in re.finditer(r'<math[^>]*display="block"[^>]*alttext="([^"]+)"', r.text):
        t = _clean(m.group(1))
        if 12 <= len(t) <= 300 and t not in eqs: eqs.append(t)
    return eqs[:limit]

def get_arxiv(aid):
    """Fetch one paper by arXiv id (e.g. 1803.11173)."""
    aid = re.sub(r"^(arxiv:|https?://arxiv.org/(abs|pdf)/)", "", aid.strip(), flags=re.I).replace(".pdf", "")
    txt = _get("https://export.arxiv.org/api/query", {"id_list": aid, "max_results": 1}, throttle=True)
    for e in ET.fromstring(txt).findall("a:entry", NS):
        i = re.sub(r"v\d+$", "", e.findtext("a:id", "", NS).rsplit("/abs/", 1)[-1])
        return dict(source="arxiv", id=i, title=_clean(e.findtext("a:title", "", NS)), authors=[_clean(a.findtext("a:name", "", NS)) for a in e.findall("a:author", NS)][:6],
                    year=int(e.findtext("a:published", "0000", NS)[:4]), abstract=_clean(e.findtext("a:summary", "", NS)), url=f"https://arxiv.org/abs/{i}", venue="arXiv", citations=None)
    return None


_emb_ok = [None]
def embed(text):
    """Dense embedding via local Ollama nomic-embed-text (cached on disk). Returns None if unavailable."""
    if _emb_ok[0] is False: return None
    ck = os.path.join(CACHE, "emb_" + hashlib.md5(text.encode()).hexdigest())
    if os.path.exists(ck): return json.load(open(ck))
    try:
        r = httpx.post("http://localhost:11434/api/embeddings", json={"model": "nomic-embed-text", "prompt": text[:1500]}, timeout=4)
        v = r.json()["embedding"]; json.dump(v, open(ck, "w")); _emb_ok[0] = True; return v
    except Exception: _emb_ok[0] = False; return None

def _gemini_embed(texts, task):
    """One batched call to the cloud embedding model (~0.5s for a whole result set). Cached per text on disk."""
    k = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not k: return None
    out, todo = [None] * len(texts), []
    for i, s in enumerate(texts):
        ck = os.path.join(CACHE, "gem_" + hashlib.md5((task + s).encode()).hexdigest())
        if os.path.exists(ck): out[i] = json.load(open(ck))
        else: todo.append(i)
    if todo:
        try:
            r = httpx.post("https://generativelanguage.googleapis.com/v1beta/models/gemini-embedding-001:batchEmbedContents", headers={"x-goog-api-key": k}, timeout=8,
                           json={"requests": [{"model": "models/gemini-embedding-001", "taskType": task, "outputDimensionality": 256, "content": {"parts": [{"text": texts[i][:1500]}]}} for i in todo]})
            if r.status_code != 200: return None
            for i, e in zip(todo, r.json()["embeddings"]):
                out[i] = e["values"]; json.dump(e["values"], open(os.path.join(CACHE, "gem_" + hashlib.md5((task + texts[i]).encode()).hexdigest()), "w"))
        except Exception: return None
    return out

def embed_scores(question, papers):
    import numpy as np
    docs = [p["title"] + ". " + p["abstract"][:800] for p in papers]
    qv = _gemini_embed([question], "RETRIEVAL_QUERY"); dv = _gemini_embed(docs, "RETRIEVAL_DOCUMENT") if qv else None
    if qv and dv and all(dv):
        q = np.array(qv[0]); return [float(np.dot(q, v) / (np.linalg.norm(q) * np.linalg.norm(v) + 1e-9)) for v in map(np.array, dv)]
    return _ollama_scores(question, papers)

def _ollama_scores(question, papers):
    from concurrent.futures import ThreadPoolExecutor
    import numpy as np
    qv = embed("search_query: " + question)
    if qv is None: return None
    with ThreadPoolExecutor(4) as ex: vs = list(ex.map(lambda p: embed("search_document: " + p["title"] + ". " + p["abstract"][:800]), papers))
    q = np.array(qv); out = []
    for v in vs:
        out.append(float(np.dot(q, v) / (np.linalg.norm(q) * np.linalg.norm(v) + 1e-9)) if v else 0.0)
    return out


# ---------------- targeted retrieval, citation chasing, full text ----------------
_GENERIC = set("quantum codes code decoding decoder decoders error correction using based paper papers explain what how why does the and for with new result results".split())
def named_targets(question):
    """Things the user names explicitly: acronyms (SOGRAND), quoted titles, 'Surname and Surname' / 'Surname et al.' author mentions."""
    t = []
    for m in re.findall(r"[\"“']([^\"”']{6,120})[\"”']", question): t.append(("title", m.strip()))
    for m in re.findall(r"\b([A-Z][A-Z0-9\-]{3,}[a-z]?)\b", question):
        if m not in ("NISQ", "QAOA", "QFT", "GHZ", "BQP", "CNOT", "SWAP") and ("title", m) not in t: t.append(("name", m))
    for m in re.findall(r"\b([A-Z][a-zé]+)\s+(?:et al\.?|and\s+[A-Z][a-zé]+|&\s+[A-Z][a-zé]+)", question): t.append(("author", m))
    for m in re.findall(r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\s+(?:codes?|algorithm|protocol|ansatz|decoder|states?)\b", question):
        if m.split()[0].lower() not in _STOP and m.lower() not in ("the", "a quantum"): t.append(("name", m))
    out, seen = [], set()
    for k, v in t:
        if v.lower() not in seen: seen.add(v.lower()); out.append((k, v))
    return out[:4]

def seen_in(target, papers):
    tl = target.lower()
    return any(tl in ((p.get("title") or "") + " " + (p.get("abstract") or "") + " " + " ".join(p.get("authors") or [])).lower() for p in papers)

def search_named(question, targets):
    """Search each named target on its own (the sentence-level query drowns acronyms and author names)."""
    ctxw = " ".join([w for w in re.findall(r"[A-Za-z]{4,}", question) if w.lower() not in _GENERIC and w.lower() not in _STOP][:3])
    qs = []
    for k, v in targets:
        qs += [f"{v} quantum", f"{v} {ctxw}".strip()] if k != "author" else [f"{v} {ctxw} quantum"]
    res, errs = search_all(qs[:6], per=5)
    return res

def chase_references(papers, question, limit=3, want_terms=()):
    """One hop of citation chasing: the most-cited references of the top papers that are on topic (foundational papers are usually cited, not re-found by keyword search)."""
    qt = set(re.findall(r"[a-z]{4,}", question.lower())) - _STOP
    out = []
    for p in papers[:2]:
        aid = p.get("id") if p.get("source") == "arxiv" else None
        if not aid: continue
        try:
            r = httpx.get(f"https://api.semanticscholar.org/graph/v1/paper/arXiv:{aid}/references", params={"fields": "title,year,abstract,citationCount,externalIds,authors", "limit": 80}, headers=UA, timeout=12)
            if r.status_code != 200: continue
            for w in r.json().get("data", []):
                c = w.get("citedPaper") or {}
                if not c.get("title") or not c.get("abstract"): continue
                words = set(re.findall(r"[a-z]{4,}", (c["title"] + " " + c["abstract"]).lower()))
                ov = len(qt & words) / (len(qt) or 1)
                hit = any(t.lower() in (c["title"] + c["abstract"]).lower() for t in want_terms)
                if ov >= .3 or hit:
                    ex = c.get("externalIds") or {}; a = ex.get("ArXiv")
                    out.append((ov + (1 if hit else 0) + min(c.get("citationCount") or 0, 500) / 1000, dict(source="arxiv" if a else "s2", id=a or ex.get("DOI") or c.get("title"), title=_clean(c["title"]), authors=[x.get("name") for x in c.get("authors", [])][:6], year=c.get("year") or 0, abstract=_clean(c["abstract"]), url=f"https://arxiv.org/abs/{a}" if a else "", venue="arXiv" if a else "", citations=c.get("citationCount"))))
        except Exception: continue
    out.sort(key=lambda x: -x[0]); return [p for _, p in out[:limit]]

_FT = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache", "fulltext")
def fulltext_paragraphs(aid, timeout=14):
    """Body paragraphs of an arXiv paper from ar5iv (cached). Empty list if unavailable."""
    os.makedirs(_FT, exist_ok=True); fp = os.path.join(_FT, re.sub(r"[^\w\.-]", "_", aid) + ".json")
    if os.path.exists(fp):
        try: return json.load(open(fp))
        except Exception: pass
    paras = []
    try:
        r = httpx.get(f"https://ar5iv.labs.arxiv.org/html/{aid}", headers=UA, timeout=timeout, follow_redirects=True)
        if r.status_code == 200:
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(r.text, "html.parser")
            for m in soup.find_all("math"): m.replace_with(" " + (m.get("alttext") or "") + " ")
            for p in soup.select("article p, .ltx_para p, p.ltx_p"):
                t = re.sub(r"\s+", " ", p.get_text(" ")).strip()
                if len(t) > 80 and t not in paras: paras.append(t)
    except Exception: paras = []
    if paras: json.dump(paras[:600], open(fp, "w"))
    return paras[:600]

def arxiv_id_of(r):
    """arXiv id for a library row: from its id, its URL, an arXiv DOI (10.48550/arxiv.X), or a Semantic Scholar DOI lookup."""
    pat = r"(\d{4}\.\d{4,5})(?:v\d+)?|([a-z\-]+/\d{7})"
    for s in (r.get("id") or "", r.get("url") or ""):
        m = re.search(r"(?:arxiv\.org/(?:abs|pdf)/|arxiv\.|^)" + pat, s, re.I)
        if m: return m.group(1) or m.group(2)
    doi = r.get("id") or ""
    if doi.startswith("10."):
        try:
            j = httpx.get(f"https://api.semanticscholar.org/graph/v1/paper/DOI:{doi}", params={"fields": "externalIds"}, headers=UA, timeout=8).json()
            return (j.get("externalIds") or {}).get("ArXiv")
        except Exception: return None
    return None

def enrich_rows_fulltext(rows, answer, max_papers=12, per_paper=10, budget=40):
    """Give the self-check the BODY text (theorems, scaling bounds) of the retrieved papers, not just abstracts. Paragraphs are picked by overlap with the answer."""
    aw = set(re.findall(r"[a-z]{5,}", answer.lower())) - _STOP
    def one(r):
        aid = arxiv_id_of(r)
        if not aid: return r, 0
        ps = fulltext_paragraphs(aid)
        if not ps: return r, 0
        top = select_for_claims(ps, answer, per_paper) or sorted(ps, key=lambda p: -len(aw & set(re.findall(r"[a-z]{5,}", p.lower()))))[:per_paper]
        r = dict(r); r["abstract"] = (r.get("abstract") or "") + "\n\n" + "\n\n".join(top)[:7000]; return r, len(top)
    from concurrent.futures import ThreadPoolExecutor, wait
    ex = ThreadPoolExecutor(6); futs = [ex.submit(one, r) for r in rows[:max_papers]]; wait(futs, timeout=budget); out, n_full = [], 0
    for r, f in zip(rows[:max_papers], futs):
        if f.done():
            rr, k = f.result(); out.append(rr); n_full += 1 if k else 0
        else: out.append(r)
    ex.shutdown(wait=False, cancel_futures=True)
    return out + rows[max_papers:], n_full


def passages(paper, query, k=3, maxlen=900, timeout=14):
    """Verbatim body paragraphs of an arXiv paper most relevant to the query (BM25): the writer reads theorems and scaling statements, not only the abstract."""
    aid = arxiv_id_of(paper)
    if not aid: return []
    ps = fulltext_paragraphs(aid, timeout=timeout)
    if not ps: return []
    sc = bm25_scores(query, ps); idx = sorted(range(len(ps)), key=lambda i: -sc[i])[:k]
    return [ps[i][:maxlen] for i in sorted(idx) if sc[i] > 0]

def _split_sents(text): return [s for s in re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", text)) if len(s) > 40]
def select_for_claims(paras, answer, per_paper=10):
    """For each sentence of the answer pick the paragraph of this paper that best matches it, so a theorem the abstract omits is still available to the checker."""
    chosen = []
    for s in _split_sents(answer):
        sc = bm25_scores(s, paras)
        i = max(range(len(paras)), key=lambda j: sc[j])
        if sc[i] > 0 and i not in chosen: chosen.append(i)
    return [paras[i] for i in chosen[:per_paper]]
