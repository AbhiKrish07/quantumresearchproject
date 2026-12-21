# Local beta validation

Local results from the development machine. These are smoke-test observations, not production capacity guarantees.

- Offline regression suite: 259 passed, 1 skipped.
- HTTPS signup, invitation, email-token verification, onboarding, account export, chat and simulation: Chromium, Firefox and WebKit smoke tests passed. Email delivery was stubbed and the model chain was forced offline.
- Track 08 prompt-to-refinement: Chromium passed with a deterministic provider fixture and real local simulation.
- JavaScript polling regression tests passed.
- Backup creation and SQLite integrity verification passed on a synthetic fixture.

## Local load smoke

One Bell simulation per distinct verified test account, isolated local server, elevated test rate limits.

| Clients | Completed | p50 | p95 |
|---|---|---|---|
| 10 | 10/10 | 0.072 s | 0.075 s |
| 50 | 50/50 | 0.302 s | 0.380 s |
| 100 | 100/100 | 0.570 s | 0.785 s |

## Offline workflow smoke

Three sequential samples per workflow, built-in offline model and local simulation.

| Workflow | Completed | p50 | p95 |
|---|---|---|---|
| Chat | 3/3 | 0.017 s | 2.030 s |
| Circuit agent | 3/3 | 0.171 s | 0.331 s |

Three samples are insufficient for a stable tail-latency estimate. No hosted provider, live quantum hardware, production deployment, SMTP delivery or independent security review was validated. See the release gate in PUBLIC_BETA.md.
