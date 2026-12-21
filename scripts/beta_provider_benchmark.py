"""Opt-in end-to-end provider benchmark for a dedicated beta test account.

Requires QRA_BENCH_EMAIL and QRA_BENCH_PASSWORD. This can incur provider costs.
Run only with --allow-hosted and a trusted HTTPS origin. No answers are logged.
"""
import argparse
import json
import os
import statistics
import time
from urllib.parse import urlsplit
import httpx


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--url", required=True)
    p.add_argument("--allow-hosted", action="store_true", help="Authorize sending the fixed test prompts to hosted providers")
    p.add_argument("--samples", type=int, default=3, choices=range(1, 11))
    args = p.parse_args()
    if not args.allow_hosted: p.error("Explicit --allow-hosted consent is required")
    url = args.url.rstrip("/")
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.netloc or parts.path: p.error("Use an HTTPS origin")
    email, password = os.getenv("QRA_BENCH_EMAIL"), os.getenv("QRA_BENCH_PASSWORD")
    if not email or not password: p.error("Set dedicated test-account credentials in the environment")
    results = {"chat": [], "circuit": []}
    headers = {"Origin":url, "X-QRA-CSRF":"1", "Sec-Fetch-Site":"same-origin"}
    with httpx.Client(base_url=url, headers=headers, timeout=240, follow_redirects=False) as client:
        r = client.post("/api/auth/login", json={"email":email, "password":password}); r.raise_for_status()
        old = client.get("/api/me").json().get("provider_consent", "local")
        client.post("/api/provider-consent", json={"allow_hosted":True}).raise_for_status()
        try:
            for _ in range(args.samples):
                start = time.monotonic(); complete = False
                try:
                    with client.stream("GET", "/api/chat", params={"q":"Explain a Bell state in two sentences.", "mode":"fast", "force":"chat"}) as r:
                        r.raise_for_status()
                        for line in r.iter_lines():
                            if line.startswith("data: "):
                                event = json.loads(line[6:])
                                if event.get("step") == "final": complete = True
                except (httpx.HTTPError, ValueError): pass
                results["chat"].append((time.monotonic()-start, complete))
                start = time.monotonic(); complete = False
                try:
                    r = client.post("/api/jobs", json={"kind":"circuit", "prompt":"Create a 3-qubit GHZ state on linear connectivity"})
                    r.raise_for_status(); jid = r.json()["job_id"]
                    while time.monotonic()-start < 240:
                        r = client.get("/api/jobs/"+jid); r.raise_for_status()
                        status = r.json()["status"]
                        if status in ("completed", "failed", "cancelled"):
                            complete = status == "completed"; break
                        time.sleep(1)
                except (httpx.HTTPError, ValueError, KeyError): pass
                results["circuit"].append((time.monotonic()-start, complete))
        finally:
            client.post("/api/provider-consent", json={"allow_hosted":old == "remote"})
            client.post("/api/auth/logout", json={})
    for name, rows in results.items():
        times = sorted(t for t, _ in rows)
        print(json.dumps({"workflow":name, "completed":sum(ok for _,ok in rows), "samples":len(rows),
                          "p50_seconds":round(statistics.median(times), 3),
                          "p95_seconds":round(times[min(len(times)-1, int(len(times)*.95))], 3)}))
    print("Consent permits hosted use; confirm actual provider selection and billing in provider telemetry.")


if __name__ == "__main__": main()
