"""Create a blinded review packet from captured answers. Keep the key private."""
import argparse
import json
import random
from pathlib import Path


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--answers", required=True, help="JSONL case_id, condition, answer, sources")
    p.add_argument("--packet", required=True)
    p.add_argument("--private-key", required=True)
    p.add_argument("--seed", type=int, required=True)
    args = p.parse_args()
    if Path(args.packet).resolve() == Path(args.private_key).resolve():
        p.error("Packet and key must be separate files")
    cases = {c["id"]: c for c in json.loads(Path("bench/expert_review_cases.json").read_text())["cases"]}
    grouped = {}
    for line in Path(args.answers).read_text().splitlines():
        if not line.strip(): continue
        row = json.loads(line)
        cid, condition = row["case_id"], row["condition"]
        if cid not in cases or not row.get("answer") or "sources" not in row:
            raise ValueError("Invalid answer record")
        if condition in grouped.setdefault(cid, {}): raise ValueError("Duplicate condition")
        grouped[cid][condition] = row
    if set(grouped) != set(cases): raise ValueError("All candidate cases must be included")
    conditions = {tuple(sorted(g)) for g in grouped.values()}
    if len(conditions) != 1 or len(next(iter(conditions))) < 2:
        raise ValueError("Each case must have the same two or more conditions")
    rng, packet, key = random.Random(args.seed), [], []
    for cid, group in sorted(grouped.items()):
        entries = list(group.items()); rng.shuffle(entries)
        for i, (condition, row) in enumerate(entries):
            label = "ABCD"[i] if i < 4 else "answer-" + str(i+1)
            packet.append(dict(case_id=cid, answer_id=label, question=cases[cid]["question"],
                answer=row["answer"], sources=row["sources"], required_claims=cases[cid]["required_claims"],
                critical_errors=cases[cid]["critical_errors"]))
            key.append(dict(case_id=cid, answer_id=label, condition=condition))
    for path, rows in ((args.packet, packet), (args.private_key, key)):
        Path(path).write_text("".join(json.dumps(r, ensure_ascii=False)+"\n" for r in rows))


if __name__ == "__main__":
    main()
