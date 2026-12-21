# Functionality and priorities

## Added

Research plans can now be inspected, downloaded as JSON, edited and rerun from the execution trace. The editor supports sub-questions, mathematical concepts and retaining or removing the proposed simulation. The server validates limits and binds the approved plan to the current owner and question. Approved runs skip the planning model and do not silently spawn extra supervisor tasks. Sources are retrieved again. Previous attachments are not automatically included. Plans expire after 24 hours and are included in account export and deletion.

## Highest-value next work

1. **Durable research jobs.** Circuit jobs reconnect after network loss. Research reports still stream without resumable execution. Persist checkpoints and make cancellation and retry explicit.
2. **Independent evaluation.** Have quantum experts adjudicate the candidate benchmark and measure citation entailment, factuality and uncertainty against a baseline.
3. **Evidence inspection.** Show exact source passages, locations and provenance beside each claim. Include an explicit unknown state when passages are unavailable.
4. **Experiment comparison from research.** Let users select two saved runs, align parameters and export a comparison with uncertainty and seed information.
5. **Live provider validation.** Measure latency, failure and cost with a dedicated consented account. Record model selection and telemetry.
6. **Release operations.** Complete deployed HTTPS, mail, backup restore, rollback, security and privacy reviews before opening public registration.

## Defer

More agents, model providers and additional quantum algorithms should follow measured failures or demonstrated demand. Each increases testing and operational cost. Current priorities are reliable execution, trustworthy evidence and usable controls.

See `ROUTER_PLANNING_RELEASE_AUDIT.md` for routing architecture and external release gates.
