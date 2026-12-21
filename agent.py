"""Qubit Research agent — multi-subagent deep-research orchestrator.

Patterns combined from the reference repos:
  gpt-researcher     planner -> parallel per-question researchers -> publisher
  Tongyi/IterResearch bounded ReAct loop; carry rolling *notes*, not raw documents
  NVIDIA AI-Q        router picks shallow vs deep; roles configured independently
  Feynman            workflows (explain / lit / compare) + citation-check verifier
  DeepResearchAgent  shared memory registry, persisted traces, reflect->revise loop
  Auto-Deep-Research orchestrator hands work to specialised agents

Pipeline:  Router -> Planner -> [Researcher x N parallel] -> Reader(equations) -> [MathExplainer x M parallel]
           -> Writer -> Verifier(cross-model) -> Reviser(loop)
`run()` yields trace events (dicts) so any UI can render the agent live."""
from __future__ import annotations
import json, re, time, os, queue, threading
from llm import Router, ContextThreadPoolExecutor
import tools
import planning

MODES = {"fast":    dict(subq=2, iters=1, concepts=1, revisions=1, k=6,  llm_verify=True,  rounds=1, fast=True,  wtok=1300),
         "shallow": dict(subq=2, iters=1, concepts=1, revisions=0, k=6,  llm_verify=True,  rounds=1, fast=False, wtok=2500),
         "deep":    dict(subq=4, iters=2, concepts=3, revisions=1, k=10, llm_verify=True,  rounds=2, fast=False, wtok=4000)}
WORKFLOWS = {
    "explain": "Focus on the mathematics: build the reader from intuition to derivation.",
    "lit": "Write a literature review: consensus, disagreements between papers, open questions.",
    "compare": "Compare approaches in a table (method, assumptions, strengths, limits), then give a verdict.",
}
import experiments as E
from llm import Mock as _Mock
llm_mock = _Mock('cache')
MAX_PARALLEL_SUBAGENTS = 4

ROUTER_SYS = """You are the ROUTER of a quantum-computing research agent. Return JSON only:
{"mode":"shallow|deep","workflow":"explain|lit|compare","assumptions":["short assumption if question is ambiguous"]}
deep = multi-part/open-ended survey; shallow = one focused concept. explain = math concept; lit = survey; compare = X vs Y."""
PLANNER_SYS = """You are the PLANNER of a quantum-computing research agent. Return JSON only:
{"sub_questions":[independent, answerable research questions],"queries":[],"seminal":["exact title of up to 2 foundational papers on this topic that you are confident exist, else empty"],"math_concepts":[formal concepts that need a derivation, e.g. "variance of gradient under 2-design"],"experiment":null or {"kind":"<catalog key>","params":{},"why":"what simulating it would show"}}
Set "experiment" ONLY if a quick simulation would test the question. CATALOG: {catalog}
Use at most {subq} sub_questions and {concepts} math_concepts. Leave "queries" empty."""
RESEARCHER_SYS = """You are a RESEARCHER subagent. Use ONLY the numbered SOURCES. Return JSON only:
{"notes":[{"claim":"finding relevant to the sub-question","source":3,"quote":"<=25 words copied VERBATIM from source 3"}],"follow_up_query":"search query for the biggest remaining gap, or null if covered"}
Max 6 notes. Every note MUST have a verbatim quote; notes whose quote is not found in the source are discarded by code."""
MATH_SYS = """You are a MATH EXPLAINER subagent for quantum computing. Explain ONE concept in LaTeX ($..$, $$..$$).
Structure: **Intuition** -> **Definition** -> **Derivation** (numbered steps, each justified) -> **Worked example** (small, numerically checkable, e.g. 1-2 qubits) -> **Assumptions & limits**.
Cite paper-specific claims as [n] using the SOURCES; mark textbook facts '(standard)'. If you are unsure of a step, say so instead of guessing."""
WRITER_SYS = """You are the PUBLISHER of a quantum research report. Combine RESEARCH NOTES and MATH SECTIONS into one coherent Markdown report.
Write the report directly: no meta-commentary about being a publisher, agent or subagent.
FALSE PREMISES: if the question assumes something the sources do not support (a result nobody has proven, a paper that does not exist, a milestone not reached), say so in the first sentence ('No such result is established: ...'), then explain what IS known, citing sources. Never invent a paper, author or result to satisfy the question.
Rules: cite every literature claim as [n] (n from SOURCES, never invent); keep LaTeX; separate 'What the literature establishes' from 'Standard derivations'; state limits/uncertainty; end with '## Next experiment' — 2-3 concrete simulator experiments (circuit, parameters, metric) that would test the claims. If sources are insufficient, say so. {workflow}"""
VERIFIER_SYS = """You are a strict VERIFIER. Check the ANSWER against SOURCES: each [n] claim must be supported by source n; no n out of range; math must have no errors (check algebra, signs, dimensions).
Return JSON only: {"supported":bool,"issues":["claim -> problem"]}"""

SUPERVISOR_SYS = """You are the SUPERVISOR. You can spawn subagents to close gaps in the work so far. Return JSON only:
{"spawn":[{"agent":"research|math|experiment","task":"a precise sub-question | a concept | an experiment request"}],"reason":"one sentence"}
Spawn at most 2, and only if something important is missing or untested. Return {"spawn":[]} if the notes already answer the question."""
EXP_SYS = """Map the request to ONE simulation. Return JSON only: {"kind":"<catalog key>","params":{}}. CATALOG: {catalog}"""

TAKE_SYS = """You are a friendly, precise quantum research assistant talking to a colleague. Given the QUESTION and the finished REPORT, return JSON only:
{"takeaway":"2-3 conversational sentences giving the direct answer in plain language (keep any [n] citation markers that already appear; do not invent new facts or citations)","suggestions":["3 short natural follow-up questions the user might ask next"]}"""
def takeaway(router, question, answer):
    try:
        _, raw = router.call("router", TAKE_SYS, f"QUESTION: {question}\n\nREPORT:\n{answer[:3500]}", max_tokens=330, temperature=0.3, fast=True)
        j = _json(raw, {}); t = str(j.get("takeaway", "")).strip()
        sg = [str(x).strip() for x in (j.get("suggestions") or []) if isinstance(x, str) and 8 < len(x) < 110][:3]
        return (t if 20 < len(t) < 700 else ""), sg
    except Exception: return "", []

def _json(txt, default):
    m = re.search(r"\{.*\}", txt or "", re.S)
    try: return json.loads(m.group(0)) if m else default
    except Exception: return default

class Registry:
    """Shared memory: one stable [n] id per paper across all subagents."""
    def __init__(s): s.items, s.by_key, s.lock = [], {}, threading.Lock()
    def add(s, p):
        k = tools._norm(p["title"])
        with s.lock:
            if k in s.by_key:
                o = s.items[s.by_key[k] - 1]; o["citations"] = o.get("citations") or p.get("citations")
                if len(p["abstract"]) > len(o["abstract"]): o["abstract"] = p["abstract"]
                if p["source"] == "arxiv": o.update(id=p["id"], url=p["url"], source="arxiv")
                return s.by_key[k]
            s.items.append(dict(p)); s.by_key[k] = len(s.items); return len(s.items)
    def get(s, i): return s.items[i - 1]
    def fmt(s, ids, abs_len=900):
        out = []
        for i in ids:
            p = s.get(i); eq = ("\n  Equations: " + " ; ".join(f"${e}$" for e in p["equations"])) if p.get("equations") else ""
            out.append(f"[{i}] {p['title']} ({', '.join(p['authors'][:3])}, {p['year']}, {p['venue']})\n  {p['abstract'][:abs_len]}{eq}")
        return "\n".join(out)

class Ctx:
    def __init__(s, router, emit, search_fn, cfg): s.router, s.emit, s.search, s.cfg, s.reg = router, emit, search_fn, cfg, Registry(); s.maths_checks = []; s.seminal = []

def _toks(t): return re.findall(r"[a-z0-9]+", t.lower())
def grounded(quote, text, thr=0.8):
    """Code-level grounding: fraction of the quote's tokens found (in order-insensitive window) in the source text."""
    q = _toks(quote); t = _toks(text)
    if len(q) < 4 or not t: return False
    ts = set(t); hit = sum(w in ts for w in q) / len(q)
    if hit < thr: return False
    joined = " ".join(t); return " ".join(q) in joined or hit >= 0.92

def researcher(ctx, i, sq):
    """Bounded ReAct-style loop: search -> read -> notes -> (gap? follow-up search). Only notes carry forward."""
    name, notes, ids, queries = f"researcher#{i}", [], [], [tools.to_query(sq)] + (list(ctx.seminal) if i == 1 else [])
    for it in range(ctx.cfg["iters"]):
        ctx.emit(agent=name, step="activity", message="Searching literature", task=sq)
        try:
            found, errs = ctx.search(queries) if getattr(ctx.search, '__name__', '') != 'search_all' else ctx.search(queries, arxiv=(i == 1 and it == 0))
        except Exception as exc:
            found, errs = [], [type(exc).__name__]
        new = [ctx.reg.add(c) for c in tools.dedupe_rank(found, sq, 6)]
        ids += [n for n in new if n not in ids]
        ctx.emit(agent=name, step="search", iteration=it, sub_question=sq, queries=queries, sources=new, errors=errs)
        if not ids: break
        src_args = (ids[:5], 350) if ctx.cfg["fast"] else (ids, 600)
        ctx.emit(agent=name, step="activity", message="Checking source quotes", task=sq)
        try:
            p, raw = ctx.router.call("researcher", RESEARCHER_SYS,
                                     f"SUB-QUESTION: {sq}\nPRIOR NOTES: {notes}\nSOURCES:\n{ctx.reg.fmt(*src_args)}", max_tokens=450 if ctx.cfg["fast"] else 700, fast=ctx.cfg["fast"])
        except Exception as exc:
            ctx.emit(agent=name, step="notes_unavailable", error_type=type(exc).__name__)
            break
        j = _json(raw, {}); got = j.get("notes") if isinstance(j.get("notes"), list) else []
        kept, dropped = [], 0
        for x in got:
            if isinstance(x, dict) and isinstance(x.get("source"), int) and x["source"] in ids and grounded(str(x.get("quote", "")), ctx.reg.get(x["source"])["abstract"]):
                kept.append(f"{x.get('claim', '')} [{x['source']}]  (evidence: \"{str(x['quote'])[:160]}\")")
                source = ctx.reg.get(x["source"])
                quote = str(x["quote"])[:300]
                exact = " ".join(quote.casefold().split()) in " ".join(source["abstract"].casefold().split())
                if len(ctx.evidence) < 100:
                    ctx.evidence.append(dict(claim=str(x.get("claim", ""))[:500], quote=quote, source_id=x["source"],
                        title=source["title"], url=source.get("url"), match="exact" if exact else "approximate",
                        basis="source abstract; extracted note, not independent verification"))
            else: dropped += 1
        notes = (notes + kept)[-12:]
        gap = j.get("follow_up_query")
        ctx.emit(agent=name, step="notes", model=str(p), n_notes=len(notes), grounded=len(kept), dropped_ungrounded=dropped, follow_up=gap)
        if not isinstance(gap, str) or not gap.strip() or it == ctx.cfg["iters"] - 1: break
        queries = [gap.strip()[:240]]
    return dict(sub_question=sq, notes=notes, ids=ids)

def math_explainer(ctx, concept, ids):
    ctx.emit(agent="math_explainer", step="activity", message="Explaining mathematics", task=concept)
    p, out = ctx.router.call("math", MATH_SYS, f"CONCEPT: {concept}\n\nSOURCES:\n{ctx.reg.fmt(ids, 500)}", max_tokens=1100 if ctx.cfg["fast"] else 2500, fast=ctx.cfg["fast"])
    import mathcheck
    checks = mathcheck.verify_text(ctx.router, out, concept)
    failed = [c for c in checks if c.get("ok") is False]
    if failed and not ctx.cfg["fast"] is None:   # self-repair: a numerically false identity goes back to the explainer once
        try:
            p, out2 = ctx.router.call("math", MATH_SYS, f"CONCEPT: {concept}\n\nSOURCES:\n{ctx.reg.fmt(ids, 500)}\n\nYOUR PREVIOUS DERIVATION CONTAINED IDENTITIES THAT FAIL A NUMERIC CHECK: " + "; ".join(c["statement"] for c in failed) + ". Rewrite the derivation with these corrected.", max_tokens=1100 if ctx.cfg["fast"] else 2500, fast=ctx.cfg["fast"])
            c2 = mathcheck.verify_text(ctx.router, out2, concept)
            if sum(1 for c in c2 if c.get("ok") is False) < len(failed): out, checks = out2, c2 + [dict(statement="derivation rewritten after a failed identity check", ok=True, method="self-repair")]
        except Exception: pass
    ctx.maths_checks.extend(checks)
    ctx.emit(agent="math_explainer", step="explained", concept=concept, chars=len(out), checks=checks)
    return concept, out

def _route(question):
    decision = planning.route(question)
    return decision["mode"], decision["workflow"]


def experiment_agent(ctx, request, spec=None, tag="experiment"):
    """Run only validated catalog experiments; failures remain visible to the supervisor."""
    if not spec or not isinstance(spec, dict) or not isinstance(spec.get("kind"), str) or spec["kind"] not in E.RUN:
        spec = None
        try:
            _, raw = ctx.router.call("structured", EXP_SYS.replace("{catalog}", json.dumps({k: dict(what=v["desc"], params=v["params"]) for k, v in E.CATALOG.items()})), f"REQUEST: {request}", max_tokens=250, temperature=0, fast=True)
            spec = _json(raw, {})
        except Exception:
            pass
    checked = planning.validate_plan({"experiment": spec}, request, ctx.cfg)
    spec = checked["experiment"]
    if not spec:
        ctx.emit(agent=tag, step="skip", reason="No valid catalog experiment fits the request")
        return None
    try:
        res = E.run(spec["kind"], spec.get("params"))
    except (ValueError, TypeError, ArithmeticError) as exc:
        ctx.emit(agent=tag, step="skip", reason="Experiment rejected: " + type(exc).__name__)
        return None
    res["request"] = request; ctx.experiments.append(res); n = len(ctx.experiments)
    ctx.emit(agent=tag, step="experiment", id=f"E{n}", kind=res["kind"], params=res["params"], summary=res["summary"], series=res["series"], xlabel=res["xlabel"], ylabel=res["ylabel"])
    return res

def orchestrate(question, router, emit, search_fn, mode=None, docs=None, approved_plan=None):
    ev = emit
    decision = planning.route(question, mode)
    mode, wf = decision["mode"], decision["workflow"]; cfg = MODES[mode]
    ctx = Ctx(router, emit, search_fn, cfg); ctx.experiments = []; ctx.evidence = []; fast = cfg["fast"]
    ev(agent="router", step="route", model="rules", **decision, assumptions=[])
    # PLAN + PREFETCH SEARCH run concurrently (no waiting on the planner to start retrieving)
    cat = json.dumps({k: dict(what=v["desc"], params=v["params"]) for k, v in E.CATALOG.items()})
    psys = PLANNER_SYS.replace("{subq}", str(cfg["subq"])).replace("{concepts}", str(cfg["concepts"])).replace("{catalog}", cat)
    ev(agent="planner", step="activity", message="Planning and retrieving initial sources")
    with ContextThreadPoolExecutor(2) as ex:
        fp = None if approved_plan is not None else ex.submit(lambda: router.call("planner", psys, f"QUESTION: {question}", max_tokens=500, fast=False))
        fs = ex.submit(lambda: search_fn([tools.to_query(question)]))
        if fp is None:
            p, proposed = None, approved_plan
        else:
            try:
                p, raw = fp.result()
                proposed = _json(raw, {})
            except Exception as exc:
                p, proposed = None, {}
                ev(agent="planner", step="fallback", reason="Planner unavailable; using the original question", error_type=type(exc).__name__)
        try:
            pre, pre_err = fs.result()
        except Exception as exc:
            pre, pre_err = [], [type(exc).__name__]
        if pre_err:
            ev(agent="researcher", step="prefetch_warning", count=len(pre_err))
    pre_ids = [ctx.reg.add(c) for c in tools.dedupe_rank(pre, question, 4)]
    plan = planning.validate_plan(proposed, question, cfg)
    ctx.seminal = plan["seminal"]; sqs = plan["sub_questions"]; concepts = plan["math_concepts"]
    exp_spec = plan["experiment"]
    ctx.plan_rec = dict(sub_questions=sqs, math_concepts=concepts, experiment=(exp_spec or {}).get("kind"),
                        seminal=ctx.seminal, warnings=plan["warnings"], routing=decision, experiment_spec=exp_spec,
                        origin="user-approved" if approved_plan is not None else "planner")
    ev(agent="planner", step="plan", model=str(p) if p else ("user-approved" if approved_plan is not None else "fallback"), sub_questions=sqs, math_concepts=concepts,
       experiment=(exp_spec or {}).get("kind"), experiment_spec=exp_spec, seminal=ctx.seminal,
       warnings=plan["warnings"], prefetched=pre_ids)
    # USER DOCUMENTS
    doc_ids = []
    for d in docs or []:
        chunks = [d["text"][i:i + 1400] for i in range(0, len(d["text"]), 1200)]
        qt = set(re.findall(r"[a-z]{4,}", question.lower()))
        top = sorted(range(len(chunks)), key=lambda i: -len(qt & set(re.findall(r"[a-z]{4,}", chunks[i].lower()))))[:2]
        for i in sorted(top): doc_ids.append(ctx.reg.add(dict(source="upload", id=d["name"], title=f"[Your file] {d['name']} (part {i + 1})", authors=["you"], year=0, abstract=chunks[i], url=f"upload:{d['name']}", venue="uploaded", citations=10**6)))
    if doc_ids: ev(agent="reader", step="uploads", sources=doc_ids)
    # STAGE A (parallel): researchers + planned experiment + equation reader
    def reader():
        arx = [n for n in pre_ids if ctx.reg.get(n)["source"] == "arxiv"][:2]
        for n in arx: ctx.reg.get(n)["equations"] = tools.fetch_equations(ctx.reg.get(n)["id"]) if search_fn is tools.search_all else []
        ev(agent="reader", step="equations", found={n: len(ctx.reg.get(n).get("equations", [])) for n in arx})
    with ContextThreadPoolExecutor(max_workers=min(MAX_PARALLEL_SUBAGENTS, len(sqs) + 2)) as ex:
        futs = [ex.submit(researcher, ctx, i, sq) for i, sq in enumerate(sqs, 1)]
        fe = ex.submit(experiment_agent, ctx, (exp_spec or {}).get("why") or question, exp_spec, "experiment#1") if exp_spec else None
        fr = ex.submit(reader); findings = [f.result() for f in futs]
        if fe: fe.result()
        fr.result()
    rank = lambda ids: sorted(set(ids), key=lambda n: -(ctx.reg.get(n).get("citations") or 0))
    all_ids = rank([n for f in findings for n in f["ids"]] + pre_ids + doc_ids)[:cfg["k"] + 4]
    if not all_ids and not ctx.experiments:
        ev(agent="orchestrator", step="final", answer="No papers retrieved (see search errors). Refusing to answer from memory.",
           sources=[], verified=False, plan=ctx.plan_rec, mode=mode, workflow=wf, question=question); return
    # STAGE B: math explainers (parallel)
    maths = []
    if concepts:
        with ContextThreadPoolExecutor(max_workers=min(MAX_PARALLEL_SUBAGENTS, len(concepts))) as ex: maths = list(ex.map(lambda c: math_explainer(ctx, c, all_ids), concepts))
    # STAGE C: SUPERVISOR decides whether to spawn more subagents (dynamic)
    # An approved plan defines the work scope; do not silently add supervisor tasks.
    for rnd in range(0 if approved_plan is not None else cfg["rounds"] - 1):
        digest = "\n".join(f"- {n}" for f in findings for n in f["notes"])[:2500]
        ev(agent="supervisor", step="activity", message="Reviewing gaps in the research")
        try: sp, sraw = router.call("planner", SUPERVISOR_SYS, f"QUESTION: {question}\nNOTES SO FAR:\n{digest}\nEXPERIMENTS RUN: {[e['kind'] for e in ctx.experiments]}\nMATH DONE: {[c for c, _ in maths]}", max_tokens=300, temperature=0)
        except Exception: break
        spawn = [x for x in (_json(sraw, {}).get("spawn") or []) if isinstance(x, dict) and x.get("agent") in ("research", "math", "experiment") and isinstance(x.get("task"), str)][:2]
        ev(agent="supervisor", step="spawn", model=str(sp), spawned=[f"{x['agent']}: {x['task'][:70]}" for x in spawn], reason=_json(sraw, {}).get("reason", ""))
        if not spawn: break
        def go(i, x):
            tag = f"{x['agent']}#s{rnd}{i}"
            if x["agent"] == "research":
                f = researcher(ctx, f"s{rnd}{i}", x["task"]); findings.append(f); return ("r", f)
            if x["agent"] == "math": return ("m", math_explainer(ctx, x["task"], all_ids))
            return ("e", experiment_agent(ctx, x["task"], None, tag))
        with ContextThreadPoolExecutor(max_workers=min(MAX_PARALLEL_SUBAGENTS, len(spawn))) as ex: outs = list(ex.map(lambda a: go(*a), enumerate(spawn)))
        for k, o in outs:
            if k == "m": maths.append(o)
        all_ids = rank(all_ids + [n for k, o in outs if k == "r" for n in o["ids"]])[:cfg["k"] + 6]
    # FOCUS GUARD: papers the user names must be among the sources. Search for them directly, then chase references of the top papers.
    ctx.warnings = []; focus_missing = []; focus_ids = []
    if search_fn is tools.search_all:
        try:
            targets = tools.named_targets(question); allp = [ctx.reg.get(n) for n in all_ids]; miss = [(k, v) for k, v in targets if not tools.seen_in(v, allp)]
            if miss:
                add = [ctx.reg.add(c) for c in tools.dedupe_rank(tools.search_named(question, miss), question + " " + " ".join(v for _, v in miss), 4)]
                focus_ids += add; all_ids = list(dict.fromkeys(add + all_ids))[:cfg["k"] + 6]
            refs = tools.chase_references([ctx.reg.get(n) for n in all_ids], question, 3, [v for _, v in targets]) if not fast or targets else []
            if refs: rid = [ctx.reg.add(c) for c in refs]; focus_ids += rid; all_ids = list(dict.fromkeys(all_ids + rid))[:cfg["k"] + 8]
            allp = [ctx.reg.get(n) for n in all_ids]; focus_missing = [v for k, v in targets if not tools.seen_in(v, allp)]
            ev(agent="researcher", step="focus", targets=[v for _, v in targets], missing=focus_missing, added=len(all_ids))
        except Exception: pass
    if focus_missing: ctx.warnings.append("I could not find these in the literature I searched: " + ", ".join(focus_missing) + ". The answer says so instead of substituting a general discussion.")
    # WRITER
    ev(agent="writer", step="activity", message="Writing the research report")
    notes = "\n".join(f"## {f['sub_question']}\n" + "\n".join(f"- {n}" for n in f["notes"]) for f in findings)
    mathtxt = "\n\n".join(f"### {c}\n{t}" for c, t in maths)
    exps = "\n".join(f"[E{i}] {e['kind']} params={json.dumps(e['params'])} RESULT={json.dumps(e['summary'])}" for i, e in enumerate(ctx.experiments, 1))
    NOSRC = "\nNO RELEVANT SOURCES were retrieved (search sources were unavailable or returned nothing on-topic). Begin with one plain sentence saying you could not retrieve papers just now, so this is a knowledge-based explanation without citations. Do NOT write any [n] citations. Be careful and flag anything you are unsure of." if not all_ids else ""
    wsys = WRITER_SYS.replace("{workflow}", WORKFLOWS[wf]) + NOSRC + ("\nSIMULATION RESULTS are computed numbers: report them as [E1], [E2] and say they are small-scale simulations, not hardware evidence." if exps else "")
    psg = ""
    try:
        keyp = list(dict.fromkeys(focus_ids + all_ids))[:2 if fast else 6]
        from llm import ContextThreadPoolExecutor as _TP
        with _TP(4) as _ex: got = list(_ex.map(lambda n: (n, tools.passages(ctx.reg.get(n), question, 3, timeout=4 if fast else 14) if search_fn is tools.search_all else []), keyp))
        psg = "\n\n".join(f"[{n}] " + " ... ".join(ps) for n, ps in got if ps)
    except Exception: psg = ""
    wsys += "\nCITATION RULE: cite ONLY the [n] tags that appear in the SOURCES, KEY SOURCES or FULL-TEXT PASSAGES blocks of this message. Never use a reference number you remember from a paper or from training, and never invent one. If the sources do not support a statement, leave it uncited or leave it out."
    if focus_missing: wsys += "\nFOCUS: the user asks specifically about " + ", ".join(focus_missing) + ". None of the SOURCES covers it. Say so in the first sentence, then answer only what the sources do support. Do NOT replace the question with a broader topic and do NOT invent bibliography numbers for it."
    prompt = f"QUESTION: {question}\n\nRESEARCH NOTES:\n{notes}\n\nMATH SECTIONS:\n{mathtxt or '(none)'}\n\nSIMULATION RESULTS:\n{exps or '(none)'}\n\nSOURCES:\n{ctx.reg.fmt(all_ids, 400)}" + (f"\n\nKEY SOURCES (the papers the user named, or foundational papers cited by the top results; they have no research notes, so read these abstracts and ground the answer in them wherever relevant):\n{ctx.reg.fmt([n for n in dict.fromkeys(focus_ids) if n in all_ids], 1300)}" if focus_ids else "") + (f"\n\nFULL-TEXT PASSAGES (verbatim from the paper bodies; cite them with the same [n]):\n{psg}" if psg else "")
    wp, answer, buf = None, "", ""
    interrupted = False
    try:
        for pp, ch in router.stream("writer", wsys, prompt, max_tokens=cfg["wtok"], fast=fast):
            wp = pp or wp; answer += ch; buf += ch
            if len(buf) >= 40 or pp is None: ev(agent="writer", step="token", text=buf); buf = ""
    except Exception as exc:
        interrupted = True
        ev(agent="writer", step="stream_interrupted", error_type=type(exc).__name__)
    if buf: ev(agent="writer", step="token", text=buf)
    wp = wp or llm_mock
    if interrupted or len(answer.split()) < 150:
        try:
            wp, replacement = router.call("writer", wsys, prompt, max_tokens=cfg["wtok"], fast=fast)
            if replacement.strip():
                answer = replacement
                ev(agent="writer", step="token", text=answer, replace=True)
                interrupted = False
        except Exception:
            if interrupted: raise RuntimeError("Report generation was interrupted; please retry")
    if not answer.strip(): raise RuntimeError("Report generation returned no answer")
    ev(agent="writer", step="draft", model=str(wp), chars=len(answer))
    # VERIFY (code check always; LLM check unless fast) <-> REVISE
    verified, vp = False, wp
    for rnd in range(cfg["revisions"] + 1):
        v = {"supported": False, "issues": ["Verification unavailable"]}
        if cfg["llm_verify"]:
            try:
                vp, vraw = router.call("verifier", VERIFIER_SYS, f"ANSWER:\n{answer}\n\nSOURCES:\n{ctx.reg.fmt(all_ids, 600)}\n\nSIMULATION RESULTS:\n{exps}", avoid=wp.family, max_tokens=700, temperature=0)
                parsed = _json(vraw, {})
                if isinstance(parsed, dict) and type(parsed.get("supported")) is bool and isinstance(parsed.get("issues"), list):
                    issues = [str(i)[:400] for i in parsed["issues"][:10]]
                    v = dict(supported=parsed["supported"] and not issues, issues=issues)
            except Exception:
                pass
        bad = sorted({n for n in map(int, re.findall(r"\[(\d+)\]", answer)) if n not in all_ids})
        if bad:
            answer = re.sub(r"\s?\[(\d+)\]", lambda m: m.group(0) if int(m.group(1)) in all_ids else "", answer)
            v["supported"] = False
            v["issues"].append(f"Removed invalid citation markers {bad}; recheck the claims")
        ev(agent="verifier", step="check", round=rnd, model=str(vp) if cfg["llm_verify"] else "citation-range check (no LLM)", cross_model=cfg["llm_verify"] and vp.family != wp.family, supported=bool(v.get("supported")), issues=v.get("issues", []) + v.get("repaired", []))
        if v.get("supported") or rnd == cfg["revisions"]: verified = bool(v.get("supported")); break
        try:
            new_wp, revised = router.call("writer", wsys, prompt + f"\n\nPREVIOUS DRAFT:\n{answer}\n\nFIX:\n- " + "\n- ".join(map(str, v["issues"])), max_tokens=cfg["wtok"], fast=fast)
            if not revised.strip(): break
            wp, answer = new_wp, revised
            ev(agent="reviser", step="revised", model=str(wp), chars=len(answer))
        except Exception as exc:
            ev(agent="reviser", step="unavailable", error_type=type(exc).__name__)
            break
    cited = sorted({int(n) for n in re.findall(r"\[(\d+)\]", answer) if int(n) in all_ids}) or all_ids
    # Use the report's opening prose for the summary without another blocking model call.
    paragraphs = [p.strip() for p in answer.split("\n\n") if p.strip()]
    tk = next((p for p in paragraphs if not p.startswith(("#", "-", "*", "`", "$")) and 20 < len(p) < 700), "")
    sug = []
    import mathcheck
    # Preserve the actual cited report text separately from extracted notes.
    report_evidence = []
    for line in answer.splitlines():
        for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z])", line):
            refs = sorted({int(n) for n in re.findall(r"\[(\d+)\]", sentence) if int(n) in all_ids})
            for n in refs:
                source = ctx.reg.get(n)
                passages = [e["quote"] for e in ctx.evidence if e["source_id"] == n][:3]
                report_evidence.append(dict(claim=sentence.strip()[:700], source_id=n,
                    title=source["title"], url=source.get("url"), passages=passages,
                    basis="Extracted notes from the cited abstract; support for this sentence is not verified"))
                if len(report_evidence) >= 100: break
            if len(report_evidence) >= 100: break
        if len(report_evidence) >= 100: break
    mc = list(ctx.maths_checks) + (mathcheck.builtin() if (ctx.experiments or ctx.maths_checks) else [])
    ev(agent="orchestrator", step="final", evidence=ctx.evidence, report_evidence=report_evidence, warnings=ctx.warnings, lib_rows=[dict(id=p.get("id"), title=p["title"], authors=(p.get("authors") or [])[:6], abstract=(p.get("abstract") or "")[:1800], year=p.get("year"), url=p.get("url", ""), venue=p.get("venue", "")) for p in ctx.reg.items if p.get("abstract")][:30], plan=getattr(ctx, "plan_rec", None), no_sources=not all_ids, answer=answer, takeaway=tk, suggestions=sug, verified=verified, maths_checks=mc, question=question, mode=mode, workflow=wf, models=dict(writer=str(wp), verifier=str(vp) if cfg["llm_verify"] else "none (fast mode)"),
       experiments=[dict(id=f"E{i}", kind=e["kind"], params=e["params"], summary=e["summary"], series=e["series"], xlabel=e["xlabel"], ylabel=e["ylabel"]) for i, e in enumerate(ctx.experiments, 1)],
       sources=[dict(n=n, title=ctx.reg.get(n)["title"], authors=ctx.reg.get(n)["authors"], year=ctx.reg.get(n)["year"], url=ctx.reg.get(n)["url"], arxiv=ctx.reg.get(n)["id"] if ctx.reg.get(n)["source"] == "arxiv" else None) for n in cited])

def run(question, router=None, mode=None, fixtures=None, save=True, docs=None, owner=None, allow_remote=False, approved_plan=None):
    """Generator of trace events. Orchestration runs in a worker thread so parallel subagents can stream events."""
    router = router or Router(); q = queue.Queue(); t0 = time.time(); log = []
    def emit(**e): e["t"] = round(time.time() - t0, 1); log.append(e); q.put(e)
    def fx(queries): return fixtures, []
    search_fn = fx if fixtures is not None else tools.search_all
    def work():
        import llm; llm.OWNER.set(owner); llm.REMOTE_CONSENT.set(bool(allow_remote))
        deadline = time.monotonic() + float(os.getenv("QRA_RESEARCH_DEADLINE_SECONDS", "180"))
        llm.DEADLINE.set(min(deadline, llm.DEADLINE.get() or deadline))
        try: orchestrate(question, router, emit, search_fn, mode or os.getenv("QRA_MODE"), docs, approved_plan)
        except Exception as e:
            import traceback; traceback.print_exc()
            emit(agent="orchestrator", step="error", error=f"{type(e).__name__}: {e}")
        q.put(None)
    threading.Thread(target=work, daemon=True).start()
    while (e := q.get()) is not None: yield e
    if save:
        import store
        store.save("agent_trace", question[:90], dict(question=question, events=log, usage=router.usage), owner=owner or "local")
