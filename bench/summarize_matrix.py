"""Rescore saved model-matrix responses using the current deterministic checker."""
import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import statistics
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bench.eval_cloud import judge
from scripts.benchmark_planning import ROUTES
from agent import _json, MODES
import planning


def wilson(k, n):
    if not n: return None
    z = 1.96; p = k/n; d = 1+z*z/n
    center = (p+z*z/(2*n))/d
    radius = z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/d
    return [round(max(0,center-radius),3), round(min(1,center+radius),3)]


def main():
    p=argparse.ArgumentParser(); p.add_argument("directory",type=Path); a=p.parse_args()
    manifest=json.loads((a.directory/"manifest.json").read_text())
    data=[json.loads(x) for x in (ROOT/"train/data/eval.jsonl").read_text().splitlines()]
    groups=defaultdict(list); seen=set()
    for line in (a.directory/"cases.jsonl").read_text().splitlines():
        r=json.loads(line); key=(r["model"],r["index"])
        if key in seen: raise ValueError("Duplicate result " + str(key))
        seen.add(key); status=r.get("status", "unscored")
        if "answer" in r:
            if r["index"] < len(data):
                status=judge(data[r["index"]],r["answer"])
            else:
                q=ROUTES[r["index"]-len(data)][0]; parsed=_json(r["answer"], {})
                plan=planning.validate_plan(parsed,q,MODES["fast"])
                status="ok" if isinstance(parsed,dict) and isinstance(parsed.get("sub_questions"),list) and not plan["warnings"] else "invalid"
        groups[r["model"],r["task"]].append((status,r))
    result=[]
    for (model,task),rows in sorted(groups.items()):
        counts=Counter(s for s,_ in rows); n=len(rows); k=counts["ok"]
        result.append(dict(model=model,task=task,n=n,counts=dict(counts),pass_fraction=round(k/n,3),
            wilson_95=wilson(k,n),median_seconds=round(statistics.median(r["seconds"] for _,r in rows),2),
            length_limited=sum(r.get("done_reason")=="length" for _,r in rows)))
    expected=(manifest["limit"] or (len(data)+len(ROUTES)))
    completion={m:dict(completed=sum(1 for model,_ in seen if model==m),expected=expected) for m in manifest["models"]}
    report=dict(completion=completion,metrics=result,
        caveat="Structured task checker and planner schema checks only; these scores do not measure research truth or hardware performance.")
    (a.directory/"summary_rescored.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report,indent=2))


if __name__=="__main__": main()
