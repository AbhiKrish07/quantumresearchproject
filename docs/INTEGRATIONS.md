# Integrations and connectors

All integrations are **off until configured**. Secrets live in environment variables (Railway variables), never in the repo.

## MCP (Claude Desktop, Cursor, VS Code, any MCP client)
Ten tools: `qkd_simulate`, `qkd_theory`, `qkd_analyse_log`, `circuit_simulate`, `classical_baseline`, `circuit_import`, `citations_export`, `citations_verify`, `noise_profile_from_calibration`, `research_ask`.

**Local (stdio)** - add to the client's MCP config:
```json
{ "mcpServers": { "qubit-research": { "command": "python3", "args": ["/path/to/qra/mcp_server.py"] } } }
```
**Remote (HTTP)** - set `QRA_MCP_TOKEN` on the server, then point the client at `https://<your-app>/mcp` with header `Authorization: Bearer <token>`.
Browsers are refused unless their origin is listed in `QRA_MCP_ALLOWED_ORIGINS`. `research_ask` uses local/offline engines unless `QRA_INTEGRATION_ALLOW_REMOTE=1`.

## Any OpenAI-compatible model (vLLM, LM Studio, llama.cpp server, OpenRouter, Together)
`QRA_OPENAI_BASE_URL=http://host:8000/v1`, `QRA_OPENAI_MODEL=<model>`, optional `QRA_OPENAI_API_KEY`. It slots in after hosted providers and before the bundled model. A loopback/private-network URL counts as local; any public host is treated as a hosted provider and needs the user's consent.

## Notes: Obsidian, Heptabase, Logseq, Notion
`POST /api/notes/export` returns a zip of linked Markdown notes (question, one note per source, index; `[n]` becomes a `[[wikilink]]`). Import the folder into Obsidian/Logseq, or drag it into Heptabase.
`POST /api/notes/notion` pushes the report to a Notion page (`NOTION_TOKEN`, `NOTION_PARENT_PAGE_ID`; share the parent page with the integration).

## QKD theory reference
`POST /api/communication/theory` - key rate versus distance for ideal single-photon BB84 with dark counts against the PLOB bound, or an observed-QBER-versus-prediction check. Ideal-model bounds, not device claims.

## Device calibration
`POST /api/hardware/noise-profile` turns IBM `backend.properties().to_dict()` (or IQM observations, or plain `p1/p2/readout`) into a profile; pass it as `noise_profile` to `/api/hardware/run` with `backend: "emulated"`.

## Observability
`GET /metrics` (Prometheus text; protect with `QRA_METRICS_TOKEN`). `deploy/` has a Prometheus config, alert rules, a Grafana dashboard and a compose file.

## Slack, Teams, email, citations, Zotero, IBM, Braket
See `.env.example` for the variables; endpoints are under `/integrations/*` and `/api/citations/*`.
