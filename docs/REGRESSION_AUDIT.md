# Integration regression audit

Scope: recent QKD, MPS, offline-engine, connector and operations commits through `52e76f7`, plus current working changes. This is a local engineering audit, not a production certification.

## Fixes

- Fixed IQM submission's undefined backend variable; verified with an injected fake device only. Hardware submissions now bound shots, require confirmation, and scope polling to the submitting owner. Hardware job IDs are full UUIDs.
- Added Braket-specific status/result handling, including mapping measured qubits into the simulator's bit order. Tested with a fake task, not AWS.
- Isolated model and replay caches by owner and hosted-provider consent. Revoking consent no longer reuses a hosted answer from the previous cache scope.
- Hardened MCP malformed tool names and numeric inputs; streamed and bounded HTTP bodies and capped concurrent MCP work.
- Cached process-level dependency/revision metadata to avoid repeated metadata scans and Git subprocesses during concurrent saves; per-save code hashes remain fresh.
- Made the optional bundled-model test respect `QRA_LOCAL=0` for deterministic offline CI.

## Verification

Run `QRA_BACKUP_HOURS=0 QRA_LOCAL=0 python3 -m pytest -q tests --ignore=tests/e2e -p no:cacheprovider --disable-warnings` for the offline regression suite, and `node tests/test_ui_phase8.js` for UI polling. The isolated Chromium Track 08 prompt-to-refinement test uses a stubbed model and real local simulation.

Live hosted providers, paid hardware, Notion, Slack, Teams, email and deployment were not exercised. Browser coverage here is Chromium only. The bundled model was disabled in the offline suite; its real runtime requires a separate machine-specific check. External service credentials/configuration and human expert benchmark adjudication remain unverified.

## Benchmark caveat

The working-tree `bench/research_bench_fast.json` is a 10-case run versus 51 cases in the committed version; its median latency is 331.2 s versus 30.9 s. Different sample sizes and potentially different provider conditions prevent a controlled comparison. Investigate provider timing and rerun matched cases with recorded configuration before claiming a speed regression or improvement. The audit did not overwrite that file.
