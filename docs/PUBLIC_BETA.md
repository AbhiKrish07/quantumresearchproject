# Public beta deployment and release gate

## Deployment mode

Public protections are **off by default** for local development. Enable them explicitly on a staging deployment before admitting users.

Required environment variables

- `QRA_PUBLIC_BETA=1`
- `QRA_PUBLIC_ORIGIN=https://your-domain.example`
- `SMTP_HOST`, `SMTP_FROM`, and optionally `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`. SMTP uses STARTTLS.
- `QRA_OPS_TOKEN` containing at least 32 random characters. Use it as a bearer token for metrics, backup status and feedback inbox.
- `QRA_BETA_INVITE_CODE` optionally restricts new registrations.

Recommended settings

- `QRA_REMOTE_USER_DAILY_TOKENS` and `QRA_REMOTE_GLOBAL_DAILY_TOKENS` bound conservative hosted token reservations. These are **not dollar limits**. Set provider-side spending caps as well.
- `QRA_RESEARCH_DEADLINE_SECONDS`, `QRA_JOB_DEADLINE_SECONDS`, `QRA_REMOTE_TIMEOUT` default to 180, 180 and 60 seconds.
- `QRA_BETA_HEAVY_PER_USER_MIN`, `QRA_RATE_PER_MIN`, `QRA_HEAVY_PER_MIN` control local rate limits. IP limits also apply and must be tuned for shared proxies.
- Public sharing and live hardware are disabled by default. Enable only after separate review with `QRA_BETA_PUBLIC_SHARING=1` and `QRA_BETA_LIVE_HARDWARE=1`.
- Keep integration secrets unset unless deliberately enabling their endpoints. Protect `/mcp` and integration routes at the edge as well.

Use one application process with a persistent, restricted volume at `/app/runs`. The Docker image runs as UID 10001. Ensure the volume is writable by that UID. SQLite, the in-memory job executor, rate limits and caches are designed for one process. Do not scale replicas without replacing these coordination mechanisms. Keep secrets outside the image. Terminate HTTPS at a trusted proxy, restrict direct access to the app, and configure trusted forwarded IPs for that proxy only. An example Nginx configuration is in `deploy/nginx-beta.conf`. Disable access logs that include query strings because chat prompts can appear in URLs.

## Operations

- Scrape `/metrics` with `Authorization: Bearer <QRA_OPS_TOKEN>`. The existing Prometheus and Grafana examples are in `deploy/`. Configure alert delivery and test it on staging.
- `/status` reports application reachability only. Check providers separately.
- Read feedback at `/api/ops/feedback` using the operations bearer token.
- Create a complete snapshot with `python scripts/backup_beta.py --data-dir runs --output /secure/backup.zip`. Verify with `python scripts/backup_beta.py --verify /secure/backup.zip`. Schedule encrypted off-host copies and enforce a retention policy. The archive contains private data and is not encrypted by the script.
- Restore only into an isolated empty volume. Verify the archive first, extract it there, start a single staging instance, and check account login, owned runs and jobs. Stop the instance before replacing a production volume. Keep the previous image and volume snapshot for rollback.
- On restart, interrupted jobs are marked failed and can be retried. Circuit jobs can reconnect to saved progress; streaming research runs cannot resume mid-generation.

## Privacy

Account export includes conversations, saved runs, jobs, feedback and review files. Account deletion requires the current password and removes active owned records and share links. Backups require separate expiry. Per-account retention is opt-in and removes old saved chats and run files during an hourly sweep. Review files and backups follow operator retention procedures. Hosted AI is opt-in, but literature searches can contact external indexes. Review the notice at `/privacy` with the operator before launch, including contact details, applicable legal obligations and actual retention periods.

## Repeatable verification

```sh
QRA_BACKUP_HOURS=0 QRA_LOCAL=0 python3 -m pytest -q tests --ignore=tests/e2e -p no:cacheprovider --disable-warnings
node tests/test_ui_phase8.js
python3 -m unittest tests.e2e.test_public_beta -v
python3 -m unittest tests.e2e.test_browser_main_flows.Track08PromptToRefinement -v
python3 scripts/beta_load.py
python3 scripts/beta_offline_benchmark.py
```

Install Playwright browser binaries and OpenSSL for the HTTPS browser test. Missing browser engines are explicitly skipped. The load script runs isolated local Bell simulations at 10, 50 and 100 concurrent verified accounts. It raises rate limits for the test and does not measure production network capacity or model latency.

Live provider tests can incur costs and transmit the fixed test prompts. Use a dedicated verified account and obtain explicit operator consent before running:

```sh
# Set QRA_BENCH_EMAIL and QRA_BENCH_PASSWORD securely in the environment.
python3 scripts/beta_provider_benchmark.py --url https://your-domain.example --allow-hosted --samples 3
```

This temporarily enables hosted consent for the test account and restores its previous local/remote choice. Confirm actual provider use and charges in provider telemetry. Real hardware validation is a separate, explicitly authorized exercise.

## Release decision

Before opening registration, record evidence for each item

- [ ] HTTPS, secure cookies, origin checks and cross-account isolation tested on deployed staging.
- [ ] Real SMTP verification and password reset delivered successfully.
- [ ] Backup restored to a clean staging volume and rollback rehearsed.
- [ ] Alerts delivered to an on-call operator; incident owner and contact published.
- [ ] Load test repeated on deployment hardware with realistic workloads and defined latency/error targets.
- [ ] Hosted benchmark run with consent, budget and provider telemetry reviewed.
- [ ] Privacy notice, deletion/retention behavior and support process reviewed.
- [ ] Independent security review completed, including hostile PDF parsing and resource exhaustion.

The local test suite and browser smoke tests do not establish production capacity or certify security. CPU-bound Python work is cooperatively timed out and cannot be forcibly stopped inside a thread. Isolate untrusted document parsing and expensive workloads in separately limited processes before unrestricted scale.

## Release evidence gate

Copy `docs/beta-release-evidence.example.json` to an operator-controlled location. Record links to actual evidence, the reviewer and a pass status for each item. With staging configuration loaded, run

```sh
python scripts/beta_release_gate.py --evidence /secure/beta-release-evidence.json
```

The gate exits nonzero when configuration or reviewed evidence is missing. It checks the recorded evidence fields, not the truth of their contents. Never mark a check passed without performing it.
