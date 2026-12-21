"""Offline engine: a deterministic, grounded stand-in for the language-model roles of the research agent. No network, no keys.
It never invents citations: notes come only from retrieved SOURCES (verbatim quotes, which the agent re-checks in code) and answers
without sources are labelled as built-in textbook notes. Used as the last resort when no model can answer."""
from __future__ import annotations
import json, re, math
from offline_kb import CARDS

STOP = set("a an the of and or to in on for with is are was were be by as at it its this that these those from how what why when which who does do can could should would about into between using use used vs versus than then there their them they we you your i not no yes if so such more most less very also".split())
tok = lambda s: [w for w in re.findall(r"[a-z0-9]+", (s or "").lower()) if w not in STOP and len(w) > 1]

def match_cards(text, k=3):
    t = (text or "").lower(); toks = set(tok(t)); scored = []
    for c in CARDS:
        s = sum(3 for kw in c["kw"] if kw in t) + sum(1 for kw in c["kw"] for w in kw.split() if w in toks and len(w) > 3)
        if s: scored.append((s, c))
    return [c for _, c in sorted(scored, key=lambda x: -x[0])[:k]]

def _sentences(text):
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z$\\(])", (text or "").replace("\n", " ")); return [p.strip() for p in parts if len(p.split()) >= 6]

def parse_sources(block):
    """[n] Title (authors, year, venue)\\n  abstract...  ->  {n: dict(title, text)}"""
    out = {}
    for m in re.finditer(r"^\[(\d+)\]\s+(.*?)\n\s{2}(.*?)(?=^\[\d+\]\s|\Z)", block or "", re.S | re.M):
        out[int(m.group(1))] = dict(title=m.group(2).strip(), text=re.sub(r"\s+", " ", m.group(3)).split("Equations:")[0].strip())
    return out

def _between(text, start, stops):
    i = text.find(start)
    if i < 0: return ""
    i += len(start); j = min([text.find(s, i) for s in stops if text.find(s, i) >= 0] or [len(text)]); return text[i:j].strip()

def pick_experiment(text):
    t = (text or "").lower()
    rules = [("mps_baseline", ["tensor network", "mps", "matrix product", "classical baseline", "bond dimension"]), ("grover_vs_classical", ["grover", "quadratic speedup", "unstructured search"]),
             ("barren_plateau", ["barren", "vanishing gradient", "plateau"]), ("trainability_depth", ["trainab", "gradient variance"]), ("vqe", ["vqe", "eigensolver", "ground state", "ansatz"]),
             ("noise_sweep", ["noise", "decoheren", "depolariz", "error rate"]), ("state_memory", ["memory", "classically simulate", "classical simulation"]), ("simulation_cost", ["simulation cost", "run time", "scaling of simulation"])]
    for kind, kws in rules:
        if any(k in t for k in kws): return kind
    return None

NEXT = {"grover_vs_classical": "Run `/advantage grover` and compare the measured scaling exponents (about 0.5 for Grover versus about 1.0 classically).",
        "mps_baseline": "Run `/advantage mps`: find the bond dimension a matrix-product-state simulator needs at each circuit depth, then decide whether a quantum run is worth its cost.",
        "barren_plateau": "Run the `barren_plateau` experiment with a local and a global cost for 2 to 6 qubits and compare how the gradient variance decays.",
        "trainability_depth": "Run `/qml` to compare local and global cost gradient variance across circuit depths with bootstrap intervals.",
        "vqe": "Run the `vqe` experiment on the transverse-field Ising chain and check that the energy converges toward the exact ground-state value.",
        "noise_sweep": "Run `noise_sweep` on a GHZ state with per-gate depolarizing noise from 0 to 5% and read where the fidelity drops below 0.9.",
        "state_memory": "Run `/advantage memory` to see at which qubit count exact state storage exceeds 16 GiB.",
        "simulation_cost": "Run `/advantage cost` to measure how exact simulation time grows per added qubit on this machine."}

class OfflineEngine:
    """Role handlers. Each returns the same text/JSON shape the corresponding model prompt asks for."""
    def handle(self, system, user):
        s = system or ""
        if "ROUTER of a quantum" in s: return self.router(user)
        if "PLANNER of a quantum" in s: return self.planner(user)
        if "SUPERVISOR" in s and "spawn" in s: return json.dumps({"spawn": [], "reason": "offline engine: no gaps it can close without retrieval"})
        if "RESEARCHER subagent" in s: return self.researcher(user)
        if "MATH EXPLAINER" in s: return self.math(user)
        if "PUBLISHER of a quantum" in s: return self.writer(s, user)
        if "strict VERIFIER" in s: return self.verifier(user)
        if "Map the request to ONE simulation" in s: return self.experiment(user)
        if "friendly, precise quantum research assistant" in s: return self.takeaway(user)
        return self.generic(user)

    def router(self, user):
        q = user.split("QUESTION:")[-1].lower(); wf = "compare" if re.search(r"\b(vs\.?|versus|compare|difference between)\b", q) else "lit" if re.search(r"\b(survey|review|state of the art|literature|recent)\b", q) else "explain"
        return json.dumps({"mode": "deep" if wf == "lit" or len(q.split()) > 40 else "shallow", "workflow": wf, "assumptions": []})

    def planner(self, user):
        q = user.split("QUESTION:")[-1].strip(); cards = match_cards(q, 2); kind = pick_experiment(q)
        exp = {"kind": kind, "params": {}, "why": "a small simulation can test the claim numerically"} if kind else None
        return json.dumps({"sub_questions": [q[:240]], "queries": [], "seminal": [], "math_concepts": [c["title"] for c in cards[:1]], "experiment": exp})

    def experiment(self, user):
        kind = pick_experiment(user); return json.dumps({"kind": kind or "grover_vs_classical", "params": {}})

    def researcher(self, user):
        sq = _between(user, "SUB-QUESTION:", ["\nPRIOR NOTES:", "\nSOURCES:"]); src = parse_sources(user.split("SOURCES:", 1)[-1]); q = set(tok(sq)); cand = []
        for n, p in src.items():
            for i, snt in enumerate(_sentences(p["text"])):
                st = set(tok(snt)); hit = len(q & st)
                if hit: cand.append((hit / math.sqrt(len(st) + 1) + (.15 if i == 0 else 0), n, snt))
        notes, seen = [], set()
        for _, n, snt in sorted(cand, key=lambda x: -x[0]):
            if snt in seen or sum(1 for x in notes if x["source"] == n) >= 2: continue
            seen.add(snt); words = snt.split(); quote = " ".join(words[:25])
            notes.append({"claim": (snt if len(words) <= 40 else " ".join(words[:40]) + "…"), "source": n, "quote": quote})
            if len(notes) >= 6: break
        return json.dumps({"notes": notes, "follow_up_query": None})

    def math(self, user):
        concept = _between(user, "CONCEPT:", ["\n\nSOURCES:", "\nSOURCES:"]); cards = match_cards(concept, 1)
        if not cards: return f"**{concept}** — no built-in derivation is available offline for this concept. (standard)\n\n**Assumptions & limits**: not derived here; consult the cited sources."
        c = cards[0]; return f"**Intuition and definition (standard)**\n\n{c['text']}\n\n**Assumptions & limits**\n\n{c['limits']}"

    def verifier(self, user):
        ans = _between(user, "ANSWER:", ["\n\nSOURCES:"]); srcs = parse_sources(user.split("SOURCES:", 1)[-1].split("\n\nSIMULATION RESULTS:")[0])
        bad = sorted({int(n) for n in re.findall(r"\[(\d+)\]", ans) if int(n) not in srcs and srcs})
        return json.dumps({"supported": not bad, "issues": [f"[{n}] is not one of the provided sources" for n in bad]})

    def takeaway(self, user):
        q = _between(user, "QUESTION:", ["\n\nREPORT:"]); rep = user.split("REPORT:", 1)[-1]; body = re.sub(r"\(evidence:.*?\"\)", " ", rep, flags=re.S); body = re.sub(r"^#+ .*$|^## .*$", " ", body, flags=re.M); body = re.sub(r"^\s*[-*\d.]+\s+", " ", body, flags=re.M)
        body = re.sub(r"[#*`$\\]|\n+", " ", body); body = re.sub(r"\s+", " ", body); snts = [x.strip() for x in re.split(r"(?<=[.!?\]])\s+(?=[A-Z])", body) if len(x.split()) >= 6]; snts = [x for x in snts if not x.lower().startswith(("what the literature", "limits and"))][:2]
        sug = [f"What are the limits of {c['title'][0].lower() + c['title'][1:] if not c['title'][:2].isupper() else c['title']}?" for c in match_cards(q, 1)] or ["What is the strongest classical baseline for this?"]
        sug += ["Which simulation would test this claim?", "What assumptions does this rely on?"]
        return json.dumps({"takeaway": (" ".join(snts)[:600]).strip() or "See the report below.", "suggestions": sug[:3]})

    def writer(self, system, user):
        q = _between(user, "QUESTION:", ["\n\nRESEARCH NOTES:"]); notes = _between(user, "RESEARCH NOTES:", ["\n\nMATH SECTIONS:"]); math = _between(user, "MATH SECTIONS:", ["\n\nSIMULATION RESULTS:"])
        exps = _between(user, "SIMULATION RESULTS:", ["\n\nSOURCES:"]); nosrc = "NO RELEVANT SOURCES" in system
        cards = match_cards(q + " " + math, 2); out = []
        if nosrc: out.append("I could not retrieve papers just now, so this is an explanation from the app's built-in textbook notes, without citations.\n")
        elif not notes.strip(): out.append("The retrieved sources did not contain findings that match this question closely enough to state anything with confidence.\n")
        if notes.strip() and not nosrc:
            out.append("## What the literature establishes\n" + notes.replace("\n## ", "\n\n### ").replace("## ", "### ", 1) + "\n")
        if math.strip() and math.strip() != "(none)": out.append("## Standard derivations\n" + math + "\n")
        elif cards: out.append("## Standard background (built-in notes)\n" + "\n\n".join(f"**{c['title']}.** {c['text']}" for c in cards) + "\n")
        if exps.strip() and exps.strip() != "(none)": out.append("## Simulation results\nThese are small-scale simulations on ideal hardware, not hardware evidence:\n" + "\n".join(f"- {l}" for l in exps.splitlines() if l.strip()) + "\n")
        lim = [c["limits"] for c in cards if c.get("limits")]
        out.append("## Limits and uncertainty\n" + ("\n".join(f"- {l}" for l in lim) if lim else "- Based only on the retrieved abstracts; full-text details were not read.") + "\n- Generated by the built-in offline engine (extractive, no language model): it quotes sources rather than interpreting them.\n")
        nxt = [NEXT[c["experiment"]] for c in cards if c.get("experiment") in NEXT]
        if any(c["id"] in ("bb84", "b92", "e91", "qber", "privacy_amplification", "trusted_node", "qrng") for c in cards):
            nxt.insert(0, "Open `/communicate`, pick a scenario, then compare the QBER with and without an eavesdropper and check it against the abort threshold.")
        kind = pick_experiment(q)
        if kind and NEXT[kind] not in nxt: nxt.insert(0, NEXT[kind])
        nxt = (nxt + ["Re-run a baseline first: simulate the smallest instance exactly and compare it with a tensor-network or classical solver before drawing a conclusion."])[:3]
        out.append("## Next experiment\n" + "\n".join(f"{i}. {t}" for i, t in enumerate(nxt, 1)))
        return "\n".join(out)

    def generic(self, user):
        cards = match_cards(user, 2)
        if cards: return "(built-in notes) " + "\n\n".join(f"**{c['title']}.** {c['text']}" for c in cards)
        return "(built-in offline engine) I can answer from my built-in notes on QKD, Grover, VQE, barren plateaus, noise, error correction and tensor networks, and run the simulators. For open-ended questions connect a model provider."

ENGINE = OfflineEngine()
