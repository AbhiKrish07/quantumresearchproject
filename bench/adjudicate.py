"""Validate independent blind reviews and adjudications. Never generates expert scores."""
import argparse
import json
import math
from collections import defaultdict
from pathlib import Path

AXES = {"factuality": 3, "citation_entailment": 2, "calibration": 2}


def read_rows(path):
    if not path:
        return []
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def validate(row):
    for key in ("case_id", "answer_id", "reviewer_id", "rationale"):
        if not isinstance(row.get(key), str) or not row[key].strip():
            raise ValueError("Missing " + key)
    for key, maximum in AXES.items():
        if type(row.get(key)) is not int or not 0 <= row[key] <= maximum:
            raise ValueError("Invalid " + key)
    if type(row.get("critical_error")) is not bool:
        raise ValueError("Invalid critical_error")
    if not isinstance(row.get("evidence"), list) or not row["evidence"]:
        raise ValueError("Evidence passages are required")


def wilson(k, n):
    if not n:
        return None
    z = 1.96
    p = k / n
    center = (p + z*z/(2*n)) / (1+z*z/n)
    half = z * math.sqrt(p*(1-p)/n + z*z/(4*n*n)) / (1+z*z/n)
    return [max(0, center-half), min(1, center+half)]


def evaluate(case_ids, answer_ids, reviews, adjudications, condition_map=None):
    grouped, decisions = defaultdict(dict), {}
    for row in reviews:
        validate(row)
        key = row["case_id"], row["answer_id"]
        if key in grouped and row["reviewer_id"] in grouped[key]:
            raise ValueError("Duplicate reviewer for " + str(key))
        grouped[key][row["reviewer_id"]] = row
    for row in adjudications:
        validate(row)
        key = row["case_id"], row["answer_id"]
        if key in decisions:
            raise ValueError("Duplicate adjudication")
        decisions[key] = row
    expected = {(c, a) for c in case_ids for a in answer_ids}
    if (set(grouped) | set(decisions)) - expected:
        raise ValueError("Unknown case or answer ID")
    if condition_map is not None and set(condition_map) != expected:
        raise ValueError("Private key must cover exactly the expected case/answer pairs")
    pending, resolved, pairs, agreements = [], [], 0, 0
    for key in sorted(expected):
        rows = list(grouped[key].values())
        if len(rows) < 2:
            pending.append({"case": key[0], "answer": key[1], "reason": "two independent reviews required"})
            continue
        if len(rows) != 2:
            raise ValueError("Exactly two primary reviews required")
        a, b = rows
        pairs += 1
        agreements += int(all(a[k] == b[k] for k in (*AXES, "critical_error")))
        conflict = any(abs(a[k]-b[k]) > 1 for k in AXES) or a["critical_error"] != b["critical_error"] or a.get("gold_dispute") or b.get("gold_dispute")
        decision = decisions.get(key)
        if conflict and (not decision or decision["reviewer_id"] in grouped[key]):
            pending.append({"case": key[0], "answer": key[1], "reason": "independent adjudication required"})
            continue
        if decision and decision["reviewer_id"] in grouped[key]:
            raise ValueError("Adjudicator must be distinct")
        score = {k: decision[k] if decision else (a[k]+b[k])/2 for k in AXES}
        score["critical_error"] = decision["critical_error"] if decision else a["critical_error"]
        resolved.append(dict(case=key[0], answer=key[1], **score))
    summaries = {}
    labels = sorted(set(condition_map.values())) if condition_map else answer_ids
    for answer in labels:
        rows = [r for r in resolved if (condition_map[(r["case"], r["answer"])] if condition_map else r["answer"]) == answer]
        n = len(rows)
        critical = sum(r["critical_error"] for r in rows)
        summaries[answer] = dict(n=n, means={k: sum(r[k] for r in rows)/n if n else None for k in AXES},
                                 critical_errors=critical, critical_rate_ci95=wilson(critical, n))
    return dict(status="review_records_complete" if expected and not pending else "pending_independent_review",
                expected=len(expected), resolved=len(resolved), pending=pending,
                exact_agreement=agreements/pairs if pairs else None, primary_pairs=pairs, summaries=summaries)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cases", default="bench/expert_review_cases.json")
    p.add_argument("--answers", nargs="+", required=True, help="Blinded answer conditions, one answer per case per condition")
    p.add_argument("--reviews")
    p.add_argument("--adjudications")
    p.add_argument("--private-key", help="Unblinding key from blind_packet; use only after scoring")
    args = p.parse_args()
    cases = json.loads(Path(args.cases).read_text())["cases"]
    key = None
    if args.private_key:
        rows = read_rows(args.private_key)
        key = {(r["case_id"], r["answer_id"]): r["condition"] for r in rows}
        if len(key) != len(rows): raise ValueError("Duplicate private key entry")
    print(json.dumps(evaluate([c["id"] for c in cases], args.answers, read_rows(args.reviews),
                              read_rows(args.adjudications), key), indent=2))


if __name__ == "__main__":
    main()
