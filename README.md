# PetDog GSC MCP

Read-only Google Search Console MCP for the PetDog SEO-SXO analytical layer.

This fork exposes Search Analytics, URL Inspection and sitemap evidence without any tools that add, delete or submit Search Console resources. The OAuth scope is fixed to:

```text
https://www.googleapis.com/auth/webmasters.readonly
```

Version: `0.4.0`

Python: `3.11+`

Transport: stdio by default; SSE is optional.

## Safety boundary

- No site add/delete operations.
- No sitemap submit/delete operations.
- No interactive OAuth or token-deletion MCP tool.
- Unknown input fields and unsupported enum values are rejected.
- Search Analytics calls use allowlisted fields and structured filters.
- URL Inspection batches are limited to 100 URLs, preserve input order and return partial results instead of discarding successful items.
- Every MCP tool is annotated `readOnlyHint=true` and `destructiveHint=false`.
- Credentials, tokens and customer data are not included in the repository or image.

## Tools

The server registers 18 tools:

### Discovery and properties

- `gsc_get_capabilities`
- `gsc_list_properties`
- `gsc_get_site_details`

### Search Analytics

- `gsc_search_analytics`
- `gsc_compare_periods`

Comparisons always use `current − previous`. Every result records the property, period, Search Console time zone (`America/Los_Angeles`), data state, pagination, completeness and the provider limitation that returned rows are not guaranteed to be exhaustive.

### Indexing and sitemaps

- `gsc_inspect_url`
- `gsc_inspect_urls`
- `gsc_list_sitemaps`
- `gsc_get_sitemap`

### PetDog SEO-SXO workflows

- `gsc_weekly_dynamics`
- `gsc_page_queries`
- `gsc_losing_pages`
- `gsc_ctr_drops`
- `gsc_position_opportunities`
- `gsc_query_cannibalization`
- `gsc_top_url_inspection`
- `gsc_sitemap_health`
- `gsc_sxo_evidence`

The workflows generate evidence for the higher PetDog analytical layer. They do not join RetailCRM, Yandex Metrica, Plerdy or Yandex Webmaster inside this provider MCP.

## Authentication

Choose one method.

### Service account

Grant the service-account email read access to the required Search Console property and set:

```bash
export GSC_CREDENTIALS_PATH=/absolute/path/to/service-account.json
export GSC_SKIP_OAUTH=true
```

The file is loaded with the read-only Search Console scope.

### Existing OAuth token

The runtime does not start a browser. Create the token once outside the MCP using Google's installed helper and the exact read-only scope:

```bash
mkdir -p "$HOME/.config/vetclub/gsc-mcp"

python -m google_auth_oauthlib.tool \
  --client-secrets /absolute/path/to/client_secret.json \
  --scope https://www.googleapis.com/auth/webmasters.readonly \
  --save \
  --credentials "$HOME/.config/vetclub/gsc-mcp/token.json"

chmod 600 "$HOME/.config/vetclub/gsc-mcp/token.json"
export GSC_CONFIG_DIR="$HOME/.config/vetclub/gsc-mcp"
export GSC_SKIP_OAUTH=false
```

Tokens that omit the declared scope or declare broader scopes are rejected. The MCP can refresh an existing token, but it never launches the authorization flow and never deletes the token.

## Local run

```bash
uv sync --frozen
uv run mcp-gsc
```

The repository `.mcp.json` uses the same locked local entrypoint.

## Docker

```bash
docker build -t petdog-gsc-mcp:0.4.0 .

docker run --rm -i \
  -e GSC_CONFIG_DIR=/run/gsc \
  -v "$HOME/.config/vetclub/gsc-mcp:/run/gsc:ro" \
  petdog-gsc-mcp:0.4.0
```

For a service account, mount only the credential file read-only and set `GSC_CREDENTIALS_PATH` to its container path.

## Verification

```bash
uv run python -m compileall gsc_server.py gsc_mcp
uv run python -m unittest discover -s tests -v
```

CI runs these checks on Python 3.11 and 3.13, followed by a tool-list assertion that all 18 tools are read-only and non-destructive.

The live canary is also read-only:

1. list visible properties;
2. confirm the PetDog property;
3. request a small finalized Search Analytics period;
4. inspect one public URL;
5. list sitemaps.

## Provider constraints

- One Search Analytics request returns at most 25,000 rows.
- The fork caps bounded pagination at 50,000 rows.
- Search Console reports dates in Pacific Time.
- Recent data may be incomplete; `firstIncompleteDate` and `firstIncompleteHour` are preserved when Google returns them.
- URL Inspection quotas are controlled by Google. The MCP adds concurrency and timeout bounds but does not bypass provider quotas.

Official references:

- [Search Analytics query](https://developers.google.com/webmaster-tools/v1/searchanalytics/query)
- [Search Analytics usage limits](https://developers.google.com/webmaster-tools/limits)
- [URL Inspection API](https://developers.google.com/webmaster-tools/v1/urlInspection.index/inspect)
- [Search Console OAuth scopes](https://developers.google.com/webmaster-tools/v1/how-tos/authorizing)

## Upstream

Forked from [AminForou/mcp-gsc](https://github.com/AminForou/mcp-gsc) at commit `b3f2ab829ebc8f8294440821b4d476d75b5edadd`, MIT licensed. The PetDog fork replaces the original mixed read/write monolith with a modular read-only implementation.
