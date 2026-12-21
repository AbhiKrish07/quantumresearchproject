"""Check release evidence and configuration. Does not deploy or contact services."""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import beta_security

REQUIRED = ("security_review", "deployed_https_auth", "smtp_delivery", "backup_restore",
            "rollback", "alert_delivery", "deployment_load", "live_provider_consent",
            "privacy_review", "browser_accessibility", "expert_research_review",
            "live_provider_reliability")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--evidence", required=True)
    args = p.parse_args()
    problems = []
    if not beta_security.enabled(): problems.append("QRA_PUBLIC_BETA is not enabled")
    try: beta_security.validate_config()
    except RuntimeError as exc: problems.append(str(exc))
    with open(args.evidence, encoding="utf-8") as f: evidence = json.load(f)
    for key in REQUIRED:
        item = evidence.get(key, {})
        if item.get("status") != "pass" or not item.get("evidence") or not item.get("reviewer"):
            problems.append("Missing reviewed evidence: " + key)
    if problems:
        print("NO-GO")
        for problem in problems: print("- " + problem)
        return 1
    print("Evidence gate passed. Release authorization remains with the operator.")
    return 0


if __name__ == "__main__": sys.exit(main())
