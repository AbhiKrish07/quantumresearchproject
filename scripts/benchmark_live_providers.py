"""Bounded live smoke benchmark using fixed synthetic prompts and configured keys.
No user documents are sent. Hosted requests may incur charges.
"""
import argparse
import json
import os
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import httpx
import llm  # loads project environment without printing secrets

PROMPTS = [
    ("concept", "In two sentences explain why measuring one qubit of an ideal Bell pair gives correlated outcomes."),
    ("structured", 'Return only JSON with keys "n" and "gates" for a two-qubit Bell circuit. Each gate has "g" and "q".'),
]


def configured():
    providers = []
    if os.getenv("GROQ_API_KEY"):
        providers.append(("groq", os.getenv("QRA_BENCH_GROQ_MODEL", "openai/gpt-oss-20b")))
    if os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"):
        providers.append(("gemini", os.getenv("QRA_BENCH_GEMINI_MODEL", "gemini-2.5-flash")))
    if os.getenv("ANTHROPIC_API_KEY") and os.getenv("ANTHROPIC_MODEL"):
        providers.append(("anthropic", os.environ["ANTHROPIC_MODEL"]))
    return providers


def request(client, provider, model, prompt):
    if provider == "groq":
        return client.post("https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": "Bearer " + os.environ["GROQ_API_KEY"]},
            json={"model": model, "max_tokens": 256, "temperature": 0,
                  "messages": [{"role": "user", "content": prompt}], **llm._groq_extra(model)})
    if provider == "gemini":
        return client.post("https://generativelanguage.googleapis.com/v1beta/models/" + model + ":generateContent",
            headers={"x-goog-api-key": os.getenv("GEMINI_API_KEY") or os.environ["GOOGLE_API_KEY"]},
            json={"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                  "generationConfig": llm._gemini_cfg(model, 256, 0)})
    return client.post("https://api.anthropic.com/v1/messages",
        headers={"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01"},
        json={"model": model, "max_tokens": 256, "messages": [{"role": "user", "content": prompt}]})


def unpack(provider, data):
    if provider == "groq":
        u = data.get("usage") or {}
        return data["choices"][0]["message"].get("content") or "", u.get("prompt_tokens"), u.get("completion_tokens"), u.get("cost")
    if provider == "gemini":
        u = data.get("usageMetadata") or {}
        output = u.get("candidatesTokenCount")
        if output is not None: output += u.get("thoughtsTokenCount", 0)
        return "".join(x.get("text", "") for x in data["candidates"][0]["content"]["parts"] if not x.get("thought")), u.get("promptTokenCount"), output, None
    u = data.get("usage") or {}
    return "".join(x.get("text", "") for x in data["content"] if x.get("type") == "text"), u.get("input_tokens"), u.get("output_tokens"), None


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--allow-hosted", action="store_true")
    p.add_argument("--output", required=True)
    p.add_argument("--samples", type=int, choices=range(1, 11), default=1)
    p.add_argument("--prices", help="Optional JSON mapping provider:model to input/output USD per million tokens")
    args = p.parse_args()
    if not args.allow_hosted:
        p.error("--allow-hosted is required for potentially billable requests")
    prices = json.loads(Path(args.prices).read_text()) if args.prices else {}
    rows = []
    with httpx.Client(timeout=45, follow_redirects=False) as client:
        for provider, model in configured():
          for sample in range(args.samples):
            for task, prompt in PROMPTS:
                start = time.monotonic()
                row = dict(provider=provider, model=model, task=task, sample=sample+1, success=False, cost_usd=None)
                try:
                    response = request(client, provider, model, prompt)
                    row["http_status"] = response.status_code
                    response.raise_for_status()
                    text, inp, out, cost = unpack(provider, response.json())
                    row.update(input_tokens=inp, output_tokens=out, success=bool(text.strip()))
                    if task == "structured":
                        try:
                            obj = json.loads(text)
                            row["valid_shape"] = isinstance(obj.get("n"), int) and isinstance(obj.get("gates"), list)
                        except (ValueError, AttributeError):
                            row["valid_shape"] = False
                    rate = prices.get(provider + ":" + model, {})
                    if isinstance(cost, (int, float)):
                        row["cost_usd"] = cost
                    elif inp is not None and out is not None and all(k in rate for k in ("input", "output")):
                        row["cost_usd"] = (inp*rate["input"] + out*rate["output"])/1_000_000
                except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
                    row["error_type"] = type(exc).__name__
                row["latency_seconds"] = round(time.monotonic()-start, 3)
                rows.append(row)
    aggregates = {}
    for provider, model in configured():
        group = [r for r in rows if r["provider"] == provider and r["model"] == model]
        latencies = sorted(r["latency_seconds"] for r in group)
        aggregates[provider + ":" + model] = dict(requests=len(group), successes=sum(r["success"] for r in group),
            p50_seconds=statistics.median(latencies), p95_seconds=latencies[max(0, __import__("math").ceil(.95*len(latencies))-1)],
            estimated_cost_usd=sum(r["cost_usd"] for r in group) if all(r["cost_usd"] is not None for r in group) else None)
    result = dict(scope="fixed synthetic requests per configured hosted provider; not end-to-end reliability",
                  requests=rows, configured_providers=len(configured()),
                  aggregates=aggregates,
                  cost_note="Null means unavailable. Supply dated provider prices for estimates.")
    Path(args.output).write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    return 0 if rows and all(r["success"] for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
