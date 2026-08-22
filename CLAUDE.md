# CLAUDE.md

Context for AI coding assistants (Claude, Cursor, Copilot, etc.) working in this repo.

## What this is

PetDog fork of the Google Search Console MCP server (upstream: AminForou/mcp-gsc, MIT). Strictly read-only, modular implementation in the `gsc_mcp/` package:

- `gsc_mcp/server.py` — FastMCP server, tool registration
- `gsc_mcp/auth.py` — credential loading (service account or pre-existing OAuth token; never interactive)
- `gsc_mcp/client.py` — Google API client with the fixed `https://www.googleapis.com/auth/webmasters.readonly` scope
- `gsc_mcp/models.py` — validated input/output models
- `gsc_mcp/analytics.py` — Search Analytics queries (allowlisted fields, structured filters, bounded pagination)
- `gsc_mcp/inspection.py` — URL Inspection (batches up to 100 URLs, order-preserving, partial results)
- `gsc_mcp/sitemaps.py` — sitemap listing/reading (no submit/delete)
- `gsc_mcp/workflows.py` — PetDog SEO-SXO evidence workflows

## Read-only boundary

- OAuth scope is hard-fixed to `webmasters.readonly`; tokens declaring other/missing scopes are rejected.
- No `add_site`/`delete_site`, no sitemap submit/delete, no interactive OAuth flow, no token-deletion tool.
- All 18 tools are annotated `readOnlyHint=true` / `destructiveHint=false`; unknown fields and unsupported enum values are rejected.

## Tools (18, all read-only)

Discovery: `gsc_get_capabilities`, `gsc_list_properties`, `gsc_get_site_details`
Analytics: `gsc_search_analytics`, `gsc_compare_periods`
Indexing/sitemaps: `gsc_inspect_url`, `gsc_inspect_urls`, `gsc_list_sitemaps`, `gsc_get_sitemap`
Workflows: `gsc_weekly_dynamics`, `gsc_page_queries`, `gsc_losing_pages`, `gsc_ctr_drops`, `gsc_position_opportunities`, `gsc_query_cannibalization`, `gsc_top_url_inspection`, `gsc_sitemap_health`, `gsc_sxo_evidence`

## Running locally

```bash
uv sync --frozen
uv run mcp-gsc
```

## Auth (non-interactive only)

- **Service account:** set `GSC_CREDENTIALS_PATH` and `GSC_SKIP_OAUTH=true`.
- **Existing OAuth token:** create it outside the MCP with Google's installed helper using the exact read-only scope, save to `$GSC_CONFIG_DIR/token.json` (e.g. `~/.config/vetclub/gsc-mcp/`). The server may refresh tokens but never launches the browser flow and never deletes tokens.

## Key environment variables

| Variable | Default | Description |
|---|---|---|
| `MCP_TRANSPORT` | `stdio` | `sse` for remote/Docker/network use |
| `MCP_HOST` | `127.0.0.1` | Host when `MCP_TRANSPORT=sse` |
| `MCP_PORT` | `3001` | Port when `MCP_TRANSPORT=sse` |
| `GSC_TOKEN_FILE` | — | Explicit path to the pre-created OAuth token file; defaults to `GSC_CONFIG_DIR/token.json` |
| `GSC_CREDENTIALS_PATH` | — | Path to service-account JSON key |
| `GSC_CONFIG_DIR` | — | Directory holding a pre-created `token.json` |
| `GSC_SKIP_OAUTH` | `false` | `true` = service-account only, never start OAuth |

## Verification

```bash
uv run python -m compileall gsc_server.py gsc_mcp
uv run python -m unittest discover -s tests -v
```

The read-only contract suite lives in `tests/test_readonly_contract.py` (no credentials needed; Google API calls are mocked).
