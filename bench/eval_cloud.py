"""Accuracy of any engine on the held-out structured tasks (circuit / paper spec / experiment), judged by simulator and exact match.
python3 bench/eval_cloud.py groq:qwen/qwen3.8-27b [N]"""
import sys, os, json, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE)); sys.path.insert(0, os.path.join(os.path.dirname(HERE), "train"))
from concurrent.futures import ThreadPoolExecutor
import llm
from agent import _json
from verify import check
def judge(r, out):
    j = _json(out, None); m = r["meta"]
    if not isinstance(j, dict): return "bad_json"
    try:
        if r["task"] == "circuit": return "ok" if check(m, j)["correct"] else "wrong"
        if r["task"] == "spec":
            claim = j.get("claim")
            return "ok" if j.get("experiment") == m["experiment"] and (m["experiment"] is None or
                isinstance(claim, dict) and claim.get("type") == m["claim"]["type"]) else "wrong"
        params = j.get("params")
        return "ok" if j.get("kind") == m["kind"] and isinstance(params, dict) and all(str(params.get(k)) == str(v) for k, v in m["params"].items()) else "wrong"
    except (AttributeError, KeyError, TypeError, ValueError, IndexError, ArithmeticError):
        return "wrong"

ERR = []
def run(spec, N=40):
    p = llm.make(spec); rows = [json.loads(l) for l in open(os.path.join(os.path.dirname(HERE), "train", "data", "eval.jsonl"))][:N]
    def f(r):
        t = time.time()
        try: out = p.chat(r["system"], r["user"], max_tokens=1400, temperature=0)
        except Exception as e: ERR.append(str(e)[:120]); return r["task"], "error", time.time() - t
        return r["task"], judge(r, out), time.time() - t
    t0 = time.time()
    with ThreadPoolExecutor(4) as ex: res = list(ex.map(f, rows))
    by = {}
    for task, v, dt in res: b = by.setdefault(task, dict(ok=0, n=0, bad_json=0, error=0, wrong=0)); b["n"] += 1; b[v] += 1
    tot = sum(b["ok"] for b in by.values()); n = len(res)
    return dict(spec=spec, n=n, accuracy=round(tot / n, 3), by_task={k: f"{b['ok']}/{b['n']}" for k, b in by.items()}, errors=sum(v == "error" for _, v, _ in res), error_sample=sorted(set(ERR))[:2], avg_latency=round(sum(d for _, _, d in res) / n, 2), wall=round(time.time() - t0, 1))
if __name__ == "__main__":
    N = int(os.getenv("N", "40")); out = [run(s, N) for s in sys.argv[1:]]
    for o in out: print(json.dumps(o), flush=True)
    json.dump(out, open(os.path.join(HERE, "eval_cloud.json"), "w"), indent=1)
