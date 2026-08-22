"""FastMCP surface for the read-only Google Search Console server.

Registers exactly 18 read-only tools, each annotated
readOnlyHint=True, destructiveHint=False, idempotentHint=True,
openWorldHint=True. There is deliberately no write, delete, submit or
interactive-auth tool, and no client call that could mutate provider state.
Stdio is the default transport; SSE settings come from the existing
environment controls. Nothing is printed to stdout outside the protocol.
"""

from __future__ import annotations

import os

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from . import __version__
from . import analytics as _analytics
from . import client as _client
from . import inspection as _inspection
from . import sitemaps as _sitemaps
from . import workflows as _workflows
from .models import (
    DATA_STATES,
    DIMENSIONS,
    SEARCH_TYPES,
    SearchAnalyticsQuery,
    SitemapRead,
    UrlInspection,
)

_RO = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=True,
)

mcp: FastMCP = FastMCP(
    "Google Search Console",
)


def _ok(payload: dict) -> dict:
    return payload


def _err(exc: Exception) -> dict:
    return {"ok": False, "error": str(exc)[:500]}


# --- capability discovery -----------------------------------------------------


@mcp.tool(annotations=_RO)
def gsc_get_capabilities() -> dict:
    """Describe this read-only GSC server: scope, tools and limitations."""
    return _ok({
        "server": "gsc-mcp-readonly",
        "version": __version__,
        "scope": ["https://www.googleapis.com/auth/webmasters.readonly"],
        "read_only": True,
        "tools": sorted({
            "gsc_get_capabilities",
            "gsc_list_properties",
            "gsc_get_site_details",
            "gsc_search_analytics",
            "gsc_compare_periods",
            "gsc_inspect_url",
            "gsc_inspect_urls",
            "gsc_list_sitemaps",
            "gsc_get_sitemap",
            "gsc_weekly_dynamics",
            "gsc_page_queries",
            "gsc_losing_pages",
            "gsc_ctr_drops",
            "gsc_position_opportunities",
            "gsc_query_cannibalization",
            "gsc_top_url_inspection",
            "gsc_sitemap_health",
            "gsc_sxo_evidence",
        }),
        "limits": {
            "batch_inspection_max_urls": _inspection.MAX_URLS,
            "workflow_row_cap": _workflows.MAX_WORKFLOW_ROWS,
            "analytics_row_cap_per_request": _client.MAX_RESULTS_CAP,
        },
        "dimensions": list(DIMENSIONS),
        "search_types": list(SEARCH_TYPES),
        "data_states": list(DATA_STATES),
        "source_timezone": _analytics.SOURCE_TIMEZONE,
        "notes": [
            "No add/delete/submit/manage or reauthentication tools exist.",
            "Rows are the provider's top rows, not guaranteed exhaustive.",
        ],
    })


# --- properties ---------------------------------------------------------------


@mcp.tool(annotations=_RO)
def gsc_list_properties() -> dict:
    """List verified Search Console properties visible to the credentials."""
    try:
        raw = _client.sites_list()
    except Exception as exc:  # noqa: BLE001
        return _err(exc)
    entries = raw.get("siteEntry") if isinstance(raw, dict) else None
    props = []
    for item in entries if isinstance(entries, list) else []:
        if not isinstance(item, dict):
            continue
        props.append({
            "site_url": item.get("siteUrl"),
            "permission_level": item.get("permissionLevel"),
        })
    props.sort(key=lambda p: str(p.get("site_url") or ""))
    return _ok({
        "source": "gsc",
        "returned_properties": len(props),
        "completeness": {"status": "complete", "reasons": []},
        "sites": props,
    })


@mcp.tool(annotations=_RO)
def gsc_get_site_details(site_url: str) -> dict:
    """Get permission level and details for one verified property."""
    try:
        read = SitemapRead(site_url=site_url)
    except Exception as exc:  # noqa: BLE001
        return _err(exc)
    try:
        raw = _client.sites_get(read.site_url)
    except Exception as exc:  # noqa: BLE001
        return _err(exc)
    return _ok({
        "source": "gsc",
        "site_url": read.site_url,
        "permission_level": raw.get("permissionLevel") if isinstance(raw, dict) else None,
        "raw": raw,
    })


# --- search analytics ---------------------------------------------------------


@mcp.tool(annotations=_RO)
def gsc_search_analytics(
    site_url: str,
    start_date: str,
    end_date: str,
    dimensions: list[str] | None = None,
    search_type: str = "web",
    data_state: str = "all",
    aggregation_type: str = "auto",
    row_limit: int = 1000,
    start_row: int = 0,
    max_rows: int = _analytics.DEFAULT_MAX_ROWS,
) -> dict:
    """Run a validated Search Analytics query with an evidence envelope."""
    try:
        query = SearchAnalyticsQuery(
            site_url=site_url,
            start_date=start_date,
            end_date=end_date,
            dimensions=dimensions or ["query"],
            type=search_type,
            data_state=data_state,
            aggregation_type=aggregation_type,
            row_limit=row_limit,
            start_row=start_row,
        )
        return _ok(_analytics.run_search_analytics(query, max_rows=max_rows))
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


@mcp.tool(annotations=_RO)
def gsc_compare_periods(
    site_url: str,
    current_start: str,
    current_end: str,
    previous_start: str,
    previous_end: str,
    dimensions: list[str] | None = None,
    search_type: str = "web",
    data_state: str = "all",
    aggregation_type: str = "auto",
    max_rows: int = _analytics.DEFAULT_MAX_ROWS,
) -> dict:
    """Compare two periods; changes are always current minus previous."""
    try:
        dims = dimensions or ["query"]
        current = SearchAnalyticsQuery(
            site_url=site_url,
            start_date=current_start,
            end_date=current_end,
            dimensions=dims,
            type=search_type,
            data_state=data_state,
            aggregation_type=aggregation_type,
        )
        previous = SearchAnalyticsQuery(
            site_url=site_url,
            start_date=previous_start,
            end_date=previous_end,
            dimensions=dims,
            type=search_type,
            data_state=data_state,
            aggregation_type=aggregation_type,
        )
        return _ok(
            _analytics.compare_periods(
                previous=previous, current=current, max_rows=max_rows
            )
        )
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


# --- url inspection -----------------------------------------------------------


@mcp.tool(annotations=_RO)
def gsc_inspect_url(
    site_url: str, inspection_url: str, language_code: str = "en"
) -> dict:
    """Inspect one URL's index status and canonicals (no live test)."""
    try:
        model = UrlInspection(
            site_url=site_url,
            inspection_url=inspection_url,
            language_code=language_code,
        )
        return _ok(_inspection.inspect_url(model))
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


@mcp.tool(annotations=_RO)
async def gsc_inspect_urls(
    site_url: str,
    inspection_urls: list[str],
    language_code: str = "en",
    concurrency: int = _inspection.DEFAULT_CONCURRENCY,
    item_timeout: float = _inspection.DEFAULT_ITEM_TIMEOUT,
) -> dict:
    """Batch-inspect up to 100 unique URLs, order-preserving and bounded."""
    urls = list(inspection_urls or [])
    if not (1 <= len(urls) <= _inspection.MAX_URLS):
        return _err(
            ValueError(
                f"inspection_urls must contain between 1 and "
                f"{_inspection.MAX_URLS} entries, got {len(urls)}"
            )
        )
    if len(set(urls)) != len(urls):
        return _err(ValueError("inspection_urls must be unique"))
    try:
        models = [
            UrlInspection(
                site_url=site_url, inspection_url=u, language_code=language_code
            )
            for u in urls
        ]
        result = await _inspection.inspect_urls(
            models, concurrency=concurrency, item_timeout=item_timeout
        )
        return _ok(result)
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


# --- sitemaps -----------------------------------------------------------------


@mcp.tool(annotations=_RO)
def gsc_list_sitemaps(site_url: str) -> dict:
    """List sitemaps for a property with errors, warnings and pending state."""
    try:
        read = SitemapRead(site_url=site_url)
        return _ok(_sitemaps.list_sitemaps(read))
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


@mcp.tool(annotations=_RO)
def gsc_get_sitemap(site_url: str, feed_uri: str) -> dict:
    """Get one sitemap's details, including contents and counts."""
    try:
        return _ok(_sitemaps.get_sitemap(site_url=site_url, feed_uri=feed_uri))
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


# --- seo-sxo workflows --------------------------------------------------------


@mcp.tool(annotations=_RO)
def gsc_weekly_dynamics(
    site_url: str,
    end_date: str | None = None,
    data_state: str = "all",
    dimensions: list[str] | None = None,
    row_limit: int = 100,
) -> dict:
    """Compare the last 7 days with the preceding 7 days."""
    try:
        return _ok(
            _workflows.weekly_dynamics(
                site_url,
                end_date=end_date,
                data_state=data_state,
                dimensions=dimensions,
                row_limit=row_limit,
            )
        )
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


@mcp.tool(annotations=_RO)
def gsc_page_queries(
    site_url: str,
    page: str,
    start_date: str,
    end_date: str,
    data_state: str = "all",
    row_limit: int = 100,
) -> dict:
    """Show queries a specific page ranked for in a period."""
    try:
        return _ok(
            _workflows.page_queries(
                site_url,
                page=page,
                start_date=start_date,
                end_date=end_date,
                data_state=data_state,
                row_limit=row_limit,
            )
        )
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


@mcp.tool(annotations=_RO)
def gsc_losing_pages(
    site_url: str,
    end_date: str | None = None,
    data_state: str = "all",
    min_previous_clicks: float = 0,
    row_limit: int = 200,
) -> dict:
    """Pages whose clicks fell versus the previous week."""
    try:
        return _ok(
            _workflows.losing_pages(
                site_url,
                end_date=end_date,
                data_state=data_state,
                min_previous_clicks=min_previous_clicks,
                row_limit=row_limit,
            )
        )
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


@mcp.tool(annotations=_RO)
def gsc_ctr_drops(
    site_url: str,
    end_date: str | None = None,
    data_state: str = "all",
    min_previous_impressions: float = 0,
    row_limit: int = 200,
) -> dict:
    """Pages whose click-through rate fell versus the previous week."""
    try:
        return _ok(
            _workflows.ctr_drops(
                site_url,
                end_date=end_date,
                data_state=data_state,
                min_previous_impressions=min_previous_impressions,
                row_limit=row_limit,
            )
        )
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


@mcp.tool(annotations=_RO)
def gsc_position_opportunities(
    site_url: str,
    start_date: str,
    end_date: str,
    data_state: str = "all",
    row_limit: int = 500,
) -> dict:
    """Queries in position bands 4-10 and 11-20 (improvement opportunities)."""
    try:
        return _ok(
            _workflows.position_opportunities(
                site_url,
                start_date=start_date,
                end_date=end_date,
                data_state=data_state,
                row_limit=row_limit,
            )
        )
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


@mcp.tool(annotations=_RO)
def gsc_query_cannibalization(
    site_url: str,
    start_date: str,
    end_date: str,
    data_state: str = "all",
    row_limit: int = 1000,
) -> dict:
    """Queries where multiple pages of the property rank simultaneously."""
    try:
        return _ok(
            _workflows.query_cannibalization(
                site_url,
                start_date=start_date,
                end_date=end_date,
                data_state=data_state,
                row_limit=row_limit,
            )
        )
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


@mcp.tool(annotations=_RO)
async def gsc_top_url_inspection(
    site_url: str,
    start_date: str,
    end_date: str,
    data_state: str = "all",
    top_n: int = 20,
) -> dict:
    """Inspect index/canonical status of the top pages by clicks."""
    try:
        return _ok(
            await _workflows.top_url_inspection(
                site_url,
                start_date=start_date,
                end_date=end_date,
                data_state=data_state,
                top_n=top_n,
            )
        )
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


@mcp.tool(annotations=_RO)
def gsc_sitemap_health(site_url: str) -> dict:
    """Read-only sitemap health summary (errors, warnings, pending)."""
    try:
        return _ok(_workflows.sitemap_health(site_url))
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


@mcp.tool(annotations=_RO)
async def gsc_sxo_evidence(
    site_url: str,
    end_date: str | None = None,
    data_state: str = "all",
    inspect_top_n: int = 10,
) -> dict:
    """Normalized read-only SEO-SXO evidence pack for the last 7 days."""
    try:
        return _ok(
            await _workflows.seo_sxo_evidence_pack(
                site_url,
                end_date=end_date,
                data_state=data_state,
                inspect_top_n=inspect_top_n,
            )
        )
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


# --- entrypoint ----------------------------------------------------------------


def main() -> None:
    """Run the server: stdio by default, SSE via existing env controls."""
    transport = os.environ.get("MCP_TRANSPORT", "stdio").strip().lower()
    if transport == "sse":
        host = os.environ.get("MCP_HOST", "127.0.0.1")
        try:
            port = int(os.environ.get("MCP_PORT", "3001"))
        except ValueError:
            port = 3001
        mcp.settings.host = host
        mcp.settings.port = port
        mcp.run(transport="sse")
    else:
        mcp.run(transport="stdio")


__all__ = ["main", "mcp"]
