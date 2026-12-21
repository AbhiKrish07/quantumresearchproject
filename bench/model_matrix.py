"""Compare installed Ollama models on the full held-out structured dataset and planner prompts.

Local-only. Results are appended per case and can be resumed with the same settings.
No model downloads or hosted provider calls are made.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import platform
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "train"))
import httpx
from agent import PLANNER_SYS, MODES, _json
from bench.eval_cloud import judge
from scripts.benchmark_planning import ROUTES
import planning


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", nargs="+", default=["qwen2.5:7b", "gemma3:4b", "llama3.2:1b", "qwen2.5:14b"])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--only", nargs="+", help="Run a subset of the manifest models for parallel workers")
    parser.add_argument("--tokens", type=int, default=512)
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    if args.tokens < 1 or args.timeout <= 0: parser.error("tokens and timeout must be positive")
    if args.only and not set(args.only).issubset(args.models): parser.error("--only must be a subset of --models")
    base = "http://127.0.0.1:11434"
    dataset = (ROOT / "train/data/eval.jsonl").read_bytes()
    rows = [json.loads(line) for line in dataset.splitlines() if line.strip()]
    cases = [dict(task=r["task"], system=r["system"], user=r["user"], original=r) for r in rows]
    cases += [dict(task="planner", system=PLANNER_SYS.replace("{subq}", "2").replace("{concepts}", "1").replace("{catalog}", "{}"),
                   user="QUESTION: " + q) for q, _, _ in ROUTES]
    if args.limit: cases = cases[:args.limit]
    args.output.mkdir(parents=True, exist_ok=True)
    meta = dict(models=args.models, tokens=args.tokens, timeout=args.timeout, limit=args.limit,
                dataset_sha256=hashlib.sha256(dataset).hexdigest(),
                cases_sha256=hashlib.sha256(json.dumps(cases, sort_keys=True).encode()).hexdigest(),
                python=platform.python_version(), temperature=0, endpoint="local Ollama")
    mf = args.output / "manifest.json"
    if mf.exists() and json.loads(mf.read_text()) != meta: parser.error("output manifest differs; use a new directory")
    mf.write_text(json.dumps(meta, indent=2) + "\n")
    results = args.output / "cases.jsonl"
    done = set()
    if results.exists():
        for line in results.read_text().splitlines():
            item = json.loads(line); done.add((item["model"], item["index"]))
    with httpx.Client(base_url=base, timeout=args.timeout) as client, results.open("a", buffering=1) as out:
        installed = {m["name"] for m in client.get("/api/tags").raise_for_status().json()["models"]}
        for model in args.models:
            if args.only and model not in args.only: continue
            if model not in installed:
                print("UNAVAILABLE", model, flush=True); continue
            for i, case in enumerate(cases):
                if (model, i) in done: continue
                t = time.perf_counter()
                record = dict(model=model, index=i, task=case["task"])
                try:
                    response = client.post("/api/chat", json=dict(model=model, stream=False, keep_alive="5m",
                        options=dict(temperature=0, num_predict=args.tokens, num_ctx=6144),
                        messages=[dict(role="system", content=case["system"]), dict(role="user", content=case["user"])]))
                    data = response.raise_for_status().json()
                    answer = data["message"]["content"]
                    record.update(answer=answer, done_reason=data.get("done_reason"),
                                  output_tokens=data.get("eval_count"), load_ns=data.get("load_duration"))
                    if case["task"] == "planner":
                        parsed = _json(answer, {})
                        plan = planning.validate_plan(parsed, case["user"][10:], MODES["fast"])
                        status = "ok" if isinstance(parsed, dict) and isinstance(parsed.get("sub_questions"), list) and not plan["warnings"] else "invalid"
                    else:
                        status = judge(case["original"], answer)
                    record["status"] = status
                except Exception as exc:
                    record.update(status="error", error_type=type(exc).__name__)
                record["seconds"] = round(time.perf_counter() - t, 3)
                out.write(json.dumps(record, ensure_ascii=False) + "\n")
                if (i + 1) % 10 == 0 or i + 1 == len(cases):
                    print(model, f"{i+1}/{len(cases)}", record["status"], record["seconds"], "s", flush=True)
    summarize(results, args.output)


def summarize(results, directory):
    groups = defaultdict(list)
    if results.exists():
        for line in results.read_text().splitlines():
            row = json.loads(line); groups[row["model"], row["task"]].append(row)
    summary = []
    for (model, task), rows in sorted(groups.items()):
        counts = Counter(r["status"] for r in rows)
        summary.append(dict(model=model, task=task, n=len(rows), counts=dict(counts),
                            accuracy=round(counts["ok"] / len(rows), 3),
                            median_seconds=round(statistics.median(r["seconds"] for r in rows), 2)))
    (directory / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__": main()
