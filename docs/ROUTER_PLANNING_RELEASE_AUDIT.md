# Router, planning and release audit

## Current decision

**NO-GO for unrestricted public beta.** Local regression and deterministic planning checks are useful evidence. Independent security and privacy review, deployed HTTPS and account isolation, real mail and alert delivery, restore and rollback, deployment load, and consented hosted-provider validation still require operator evidence. No external reviewer or deployment result was supplied for this audit. Quantum hardware has not been validated.

## How requests are handled

1. The chat router in `server.py` distinguishes ordinary chat, research, circuit, review and task requests. Explicit commands and Agent mode affect the choice. Quantum keywords and a bounded classifier handle ambiguous requests. Routing and context rewriting run in a streamed worker.
2. Research uses `planning.route` to select explain, literature or compare and a fast, shallow or deep budget. These decisions are deterministic rules. An explicit mode takes precedence. The trace records the rule and mode reason.
3. The configured planner role proposes sub-questions, mathematical concepts, optional foundational search terms and an optional catalog experiment. The planner is called with its role-specific provider chain even in fast mode. No model training is performed by this application.
4. `planning.validate_plan` bounds and deduplicates tasks, checks experiment names and parameters against the catalog, and rejects invalid proposals. Missing questions fall back to the original request. Foundational titles are search hints and are not verified citations.
5. Initial retrieval and planning run concurrently. Search and planner failures are surfaced separately. Research subagents gather source notes, mathematical explainers handle concepts, and the bounded supervisor can request additional work in deep mode. Experiment execution still validates parameters at the execution boundary.
6. The writer streams a report. Interrupted streams are retried as a replacement or fail visibly. The verifier checks citation ranges and requests a model assessment. Invalid or unavailable verdicts cannot mark the report supported. Model verification is not independent expert review or proof of correctness.

The research plan and routing reason appear in the execution trace. Provider selection, consent, budgets and deadlines are enforced by `llm.py`. A model may fall back to a built-in offline engine; its output does not establish hosted-model quality. A live stream cannot resume after a network disconnect.

## Local evidence

Run from `qra`:

```sh
python3 scripts/benchmark_planning.py --output /tmp/planning-results.json
QRA_BACKUP_HOURS=0 QRA_LOCAL=0 python3 -m pytest -q tests --ignore=tests/e2e -p no:cacheprovider --disable-warnings
node tests/test_ui_phase8.js
node tests/test_ui_stream_recovery.js
QRA_BACKUP_HOURS=0 QRA_LOCAL=0 python3 -m unittest tests.e2e.test_browser_main_flows.Track08PromptToRefinement.test_research_plan_and_route_are_visible -v
```

The planning benchmark covers 20 labeled synthetic routes and 12 plan-validation fixtures. It measures deterministic routing and schema handling only. It does not score model planning quality, retrieval relevance or hardware behavior. Results are in `bench/planning_local.json`.

## External release evidence still required

Record the deployment revision, date, environment, owner, artifacts and reviewer for each check in an operator-controlled copy of `docs/beta-release-evidence.example.json`.

- Deploy staging with HTTPS and verify secure sessions, cross-account access and CSRF defenses.
- Deliver real verification and reset mail, and trigger an alert to the on-call operator.
- Restore an encrypted backup into an isolated volume and rehearse rollback.
- Run representative deployment load with declared latency and error targets.
- Obtain explicit hosted-provider consent and a budget for a dedicated test account. Run `scripts/beta_provider_benchmark.py` against the trusted HTTPS origin with `--allow-hosted`. Confirm provider selection and charges in provider telemetry.
- Have independent reviewers assess security, privacy, accessibility and the research benchmark. Follow `bench/EXPERT_REVIEW.md` for quantum answer adjudication.
- Run live hardware validation separately only with hardware authorization and recorded job identifiers.

Run `python3 scripts/beta_release_gate.py --evidence /secure/beta-release-evidence.json` with staging configuration. The gate checks evidence fields and configuration. It cannot establish that the evidence is truthful or grant release authorization.
