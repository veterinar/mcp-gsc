"""Deterministic, pure read-only SEO-SXO workflows over the existing modules.

Every function orchestrates only analytics, inspection and sitemaps reads.
No other providers, no state changes. Each result carries period,
timezone, data state, completeness and a caveat. Outputs are bounded:
small row sets, never full exports.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import analytics, inspection, sitemaps
from .models import (
    DateRange,
    FilterGroup,
    SearchAnalyticsFilter,
    SearchAnalyticsQuery,
    SitemapRead,
    UrlInspection,
)

SOURCE = "gsc"
SOURCE_TIMEZONE = ZoneInfo("America/Los_Angeles")
MAX_WORKFLOW_ROWS = 1000
OPPORTUNITY_BANDS = ((4.0, 10.0, "4-10"), (11.0, 20.0, "11-20"))
CANNIBALIZATION_MIN_PAGES = 2
TOP_URL_LIMIT = 100

WORKFLOW_CAVEAT = (
    "Derived from returned GSC rows only (top rows, not a guaranteed "
    "exhaustive export); recent days may be incomplete. Read-only: no "
    "provider state was changed."
)


class WorkflowError(Exception):
    """Raised for invalid workflow parameters."""


def _iso(d: date) -> str:
    return d.isoformat()


def _window(end: date, days: int) -> DateRange:
    start = end - timedelta(days=days - 1)
    return DateRange(start_date=_iso(start), end_date=_iso(end))


def _previous_window(window: DateRange) -> DateRange:
    span = (
        date.fromisoformat(window.end_date) - date.fromisoformat(window.start_date)
    ).days + 1
    prev_end = date.fromisoformat(window.start_date) - timedelta(days=1)
    return _window(prev_end, span)


def _parse_end(end_date: str | None) -> date:
    if end_date is None:
        return datetime.now(SOURCE_TIMEZONE).date() - timedelta(days=1)
    DateRange(start_date=end_date, end_date=end_date)  # validates format
    return date.fromisoformat(end_date)


def _base_query(
    site_url: str,
    window: DateRange,
    dimensions: list[str],
    data_state: str,
    row_limit: int,
    filters: list[FilterGroup] | None = None,
) -> SearchAnalyticsQuery:
    return SearchAnalyticsQuery(
        site_url=site_url,
        dimensions=dimensions,
        start_date=window.start_date,
        end_date=window.end_date,
        data_state=data_state,
        row_limit=min(row_limit, MAX_WORKFLOW_ROWS),
        dimension_filter_groups=filters or [],
    )


def _context(window: DateRange, data_state: str) -> dict:
    return {
        "source": SOURCE,
        "timezone": analytics.SOURCE_TIMEZONE,
        "data_state": data_state,
        "period": {
            "start_date": window.start_date,
            "end_date": window.end_date,
        },
        "caveat": WORKFLOW_CAVEAT,
    }


def _run(query: SearchAnalyticsQuery) -> dict:
    return analytics.run_search_analytics(query, max_rows=MAX_WORKFLOW_ROWS)


def _num(value) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return None


# --- weekly dynamics ---------------------------------------------------------


def weekly_dynamics(
    site_url: str,
    end_date: str | None = None,
    data_state: str = "all",
    dimensions: list[str] | None = None,
    row_limit: int = 100,
) -> dict:
    """Compare the last 7 days with the preceding 7 days for keys."""
    dims = dimensions or ["query"]
    if not isinstance(dims, list) or not dims:
        raise WorkflowError("dimensions must be a non-empty list")
    current = _window(_parse_end(end_date), 7)
    previous = _previous_window(current)
    cur_q = _base_query(site_url, current, dims, data_state, row_limit)
    prev_q = _base_query(site_url, previous, dims, data_state, row_limit)
    comparison = analytics.compare_periods(
        previous=prev_q, current=cur_q, max_rows=min(row_limit, MAX_WORKFLOW_ROWS)
    )
    out = _context(current, data_state)
    out.update({
        "site_url": site_url,
        "workflow": "weekly_dynamics",
        "dimensions": dims,
        "comparison": comparison,
    })
    return out


# --- queries for one page ----------------------------------------------------


def page_queries(
    site_url: str,
    page: str,
    start_date: str,
    end_date: str,
    data_state: str = "all",
    row_limit: int = 100,
) -> dict:
    """Queries for a specific page via a structured page filter."""
    window = DateRange(start_date=start_date, end_date=end_date)
    group = FilterGroup(
        filters=[SearchAnalyticsFilter(dimension="page", expression=page)]
    )
    query = _base_query(
        site_url, window, ["query"], data_state, row_limit, filters=[group]
    )
    envelope = _run(query)
    out = _context(window, data_state)
    out.update({
        "site_url": site_url,
        "workflow": "page_queries",
        "page_filter": page,
        "result": envelope,
    })
    return out


# --- losing pages / CTR drops ------------------------------------------------


def _period_rows(result: dict) -> list[dict]:
    return [r for r in result.get("rows", []) if isinstance(r, dict)]


def losing_pages(
    site_url: str,
    end_date: str | None = None,
    data_state: str = "all",
    min_previous_clicks: float = 0,
    row_limit: int = 200,
) -> dict:
    """Pages whose clicks fell, current-minus-previous."""
    current = _window(_parse_end(end_date), 7)
    previous = _previous_window(current)
    cur_q = _base_query(site_url, current, ["page"], data_state, row_limit)
    prev_q = _base_query(site_url, previous, ["page"], data_state, row_limit)
    comparison = analytics.compare_periods(
        previous=prev_q, current=cur_q, max_rows=min(row_limit, MAX_WORKFLOW_ROWS)
    )
    losers = []
    for row in _period_rows(comparison):
        prev_clicks = _num(row.get("previous", {}).get("clicks"))
        delta = _num(row.get("clicks_delta"))
        if prev_clicks is None or delta is None or delta >= 0:
            continue
        if prev_clicks < min_previous_clicks:
            continue
        losers.append(row)
    out = _context(current, data_state)
    out.update({
        "site_url": site_url,
        "workflow": "losing_pages",
        "window_days": 7,
        "criteria": "clicks_delta < 0 (current minus previous)",
        "returned_losers": len(losers),
        "comparison": comparison,
        "losers": losers,
    })
    return out


def ctr_drops(
    site_url: str,
    end_date: str | None = None,
    data_state: str = "all",
    min_previous_impressions: float = 0,
    row_limit: int = 200,
) -> dict:
    """Pages whose CTR fell, current-minus-previous."""
    current = _window(_parse_end(end_date), 7)
    previous = _previous_window(current)
    cur_q = _base_query(site_url, current, ["page"], data_state, row_limit)
    prev_q = _base_query(site_url, previous, ["page"], data_state, row_limit)
    comparison = analytics.compare_periods(
        previous=prev_q, current=cur_q, max_rows=min(row_limit, MAX_WORKFLOW_ROWS)
    )
    drops = []
    for row in _period_rows(comparison):
        prev_impr = _num(row.get("previous", {}).get("impressions"))
        delta = _num(row.get("ctr_delta"))
        if delta is None or delta >= 0:
            continue
        if prev_impr is not None and prev_impr < min_previous_impressions:
            continue
        drops.append(row)
    out = _context(current, data_state)
    out.update({
        "site_url": site_url,
        "workflow": "ctr_drops",
        "window_days": 7,
        "criteria": "ctr_delta < 0 (current minus previous)",
        "returned_drops": len(drops),
        "comparison": comparison,
        "drops": drops,
    })
    return out


# --- position opportunities --------------------------------------------------


def position_opportunities(
    site_url: str,
    start_date: str,
    end_date: str,
    data_state: str = "all",
    row_limit: int = 500,
) -> dict:
    """Rows in position bands 4-10 and 11-20 (improvable, near-top)."""
    window = DateRange(start_date=start_date, end_date=end_date)
    query = _base_query(
        site_url, window, ["query", "page"], data_state, row_limit
    )
    envelope = _run(query)
    bands: dict[str, list[dict]] = {label: [] for _, _, label in OPPORTUNITY_BANDS}
    for row in _period_rows(envelope):
        pos = _num(row.get("position"))
        keys = row.get("keys") if isinstance(row.get("keys"), list) else [None, None]
        if pos is None:
            continue
        for low, high, label in OPPORTUNITY_BANDS:
            if low <= pos <= high:
                bands[label].append({
                    "keys": keys,
                    "clicks": row.get("clicks"),
                    "impressions": row.get("impressions"),
                    "ctr": row.get("ctr"),
                    "position": pos,
                })
                break
    for label in bands:
        bands[label].sort(
            key=lambda r: (-(_num(r.get("impressions")) or 0.0), _num(r.get("position")) or 0.0)
        )
        bands[label] = bands[label][:50]
    out = _context(window, data_state)
    out.update({
        "site_url": site_url,
        "workflow": "position_opportunities",
        "bands": {"4-10": 0, "11-20": 0},
        "criteria": "average position within inclusive bands 4-10 and 11-20",
        "bands_detail": bands,
        "result_meta": {
            k: envelope[k]
            for k in ("completeness", "returned_rows", "caveat")
            if k in envelope
        },
    })
    out["bands"] = {label: len(rows) for label, rows in bands.items()}
    return out


# --- query cannibalization ---------------------------------------------------


def query_cannibalization(
    site_url: str,
    start_date: str,
    end_date: str,
    data_state: str = "all",
    row_limit: int = 1000,
) -> dict:
    """Queries where multiple pages rank simultaneously."""
    window = DateRange(start_date=start_date, end_date=end_date)
    query = _base_query(
        site_url, window, ["query", "page"], data_state, row_limit
    )
    envelope = _run(query)
    by_query: dict[str, list[dict]] = {}
    for row in _period_rows(envelope):
        keys = row.get("keys") if isinstance(row.get("keys"), list) else []
        if len(keys) < 2 or not isinstance(keys[0], str):
            continue
        by_query.setdefault(keys[0], []).append({
            "page": keys[1] if isinstance(keys[1], str) else None,
            "clicks": row.get("clicks"),
            "impressions": row.get("impressions"),
            "ctr": row.get("ctr"),
            "position": row.get("position"),
        })
    cannibalized = []
    for q, pages in by_query.items():
        if len(pages) < CANNIBALIZATION_MIN_PAGES:
            continue
        ranked = [p for p in pages if _num(p.get("position")) is not None]
        ranked.sort(key=lambda p: _num(p["position"]) or 0.0)
        cannibalized.append({"query": q, "pages": ranked[:10]})
    cannibalized.sort(key=lambda c: -len(c["pages"]))
    cannibalized = cannibalized[:50]
    out = _context(window, data_state)
    out.update({
        "site_url": site_url,
        "workflow": "query_cannibalization",
        "criteria": "same query appearing across multiple pages in returned rows",
        "returned_queries": len(cannibalized),
        "result_meta": {
            k: envelope[k]
            for k in ("completeness", "returned_rows", "caveat")
            if k in envelope
        },
        "cannibalized_queries": cannibalized,
    })
    return out


# --- top URL inspection ------------------------------------------------------


async def top_url_inspection(
    site_url: str,
    start_date: str,
    end_date: str,
    data_state: str = "all",
    top_n: int = 20,
) -> dict:
    """Inspect (index/canonical, max 100) the top pages by clicks."""
    if not isinstance(top_n, int) or isinstance(top_n, bool) or not (1 <= top_n <= TOP_URL_LIMIT):
        raise WorkflowError(f"top_n must be between 1 and {TOP_URL_LIMIT}")
    window = DateRange(start_date=start_date, end_date=end_date)
    query = _base_query(site_url, window, ["page"], data_state, MAX_WORKFLOW_ROWS)
    envelope = _run(query)
    pages = []
    for row in _period_rows(envelope):
        keys = row.get("keys") if isinstance(row.get("keys"), list) else []
        if keys and isinstance(keys[0], str):
            pages.append((row.get("clicks") or 0, keys[0]))
    pages.sort(key=lambda p: (-p[0], p[1]))
    top = pages[:top_n]
    inspections = [UrlInspection(site_url=site_url, inspection_url=url) for _, url in top]
    if not inspections:
        out = _context(window, data_state)
        out.update({
            "site_url": site_url,
            "workflow": "top_url_inspection",
            "requested_urls": 0,
            "batch": None,
            "reason": "no pages returned for the period",
        })
        return out
    batch = await inspection.inspect_urls(
        inspections,
        concurrency=inspection.DEFAULT_CONCURRENCY,
        item_timeout=inspection.DEFAULT_ITEM_TIMEOUT,
    )
    discrepancies = []
    for item in batch.get("results", []):
        canonical = item.get("canonical") or {}
        if canonical.get("discrepancy") is True:
            discrepancies.append({
                "inspection_url": item.get("inspection_url"),
                "google": canonical.get("google"),
                "user": canonical.get("user"),
            })
    out = _context(window, data_state)
    out.update({
        "site_url": site_url,
        "workflow": "top_url_inspection",
        "selection": "top pages by clicks in period",
        "requested_urls": len(inspections),
        "batch": batch,
        "canonical_discrepancies": discrepancies,
    })
    return out


# --- sitemap health ----------------------------------------------------------


def sitemap_health(site_url: str) -> dict:
    """Read-only sitemap health summary from sitemaps.list."""
    listing = sitemaps.list_sitemaps(SitemapRead(site_url=site_url))
    unhealthy = [
        s for s in listing.get("sitemaps", [])
        if (_num(s.get("errors")) or 0) > 0 or (_num(s.get("warnings")) or 0) > 0
    ]
    pending = [s for s in listing.get("sitemaps", []) if s.get("is_pending")]
    status = "healthy" if not unhealthy else "issues_found"
    return {
        "source": SOURCE,
        "site_url": site_url,
        "workflow": "sitemap_health",
        "timezone": analytics.SOURCE_TIMEZONE,
        "data_state": "not_applicable",
        "period": None,
        "status": status,
        "returned_sitemaps": listing.get("returned_sitemaps", 0),
        "unhealthy_sitemaps": len(unhealthy),
        "pending_sitemaps": len(pending),
        "completeness": listing.get("completeness"),
        "caveat": WORKFLOW_CAVEAT + " " + listing.get("caveat", ""),
        "detail": listing,
    }


# --- normalized evidence pack ------------------------------------------------


async def seo_sxo_evidence_pack(
    site_url: str,
    end_date: str | None = None,
    data_state: str = "all",
    inspect_top_n: int = 10,
) -> dict:
    """Compact normalized SEO-SXO evidence pack (read-only, GSC only)."""
    end = _parse_end(end_date)
    week = _window(end, 7)
    prev = _previous_window(week)
    pack: dict = _context(week, data_state)
    pack.update({
        "site_url": site_url,
        "workflow": "seo_sxo_evidence_pack",
        "previous_period": {"start_date": prev.start_date, "end_date": prev.end_date},
        "read_only": True,
        "sections": {},
    })

    sections: dict = {}
    sections["weekly_dynamics"] = weekly_dynamics(
        site_url, end_date=end_date, data_state=data_state, row_limit=50
    )
    sections["losing_pages"] = losing_pages(
        site_url, end_date=end_date, data_state=data_state, row_limit=100
    )
    sections["ctr_drops"] = ctr_drops(
        site_url, end_date=end_date, data_state=data_state, row_limit=100
    )
    sections["position_opportunities"] = position_opportunities(
        site_url, start_date=week.start_date, end_date=week.end_date,
        data_state=data_state, row_limit=500,
    )
    sections["query_cannibalization"] = query_cannibalization(
        site_url, start_date=week.start_date, end_date=week.end_date,
        data_state=data_state, row_limit=1000,
    )
    sections["top_url_inspection"] = await top_url_inspection(
        site_url, start_date=week.start_date, end_date=week.end_date,
        data_state=data_state, top_n=inspect_top_n,
    )
    sections["sitemap_health"] = sitemap_health(site_url)

    # Compact: keep section envelopes but bound their heavy row lists.
    for name, section in sections.items():
        if isinstance(section.get("comparison"), dict):
            comparison = section["comparison"]
            comparison["rows"] = comparison.get("rows", [])[:20]
            for period_key in ("previous", "current"):
                period = comparison.get(period_key)
                if isinstance(period, dict):
                    period["rows"] = period.get("rows", [])[:20]
    pack["sections"] = sections
    return pack


__all__ = [
    "MAX_WORKFLOW_ROWS",
    "OPPORTUNITY_BANDS",
    "TOP_URL_LIMIT",
    "WorkflowError",
    "ctr_drops",
    "losing_pages",
    "page_queries",
    "position_opportunities",
    "query_cannibalization",
    "seo_sxo_evidence_pack",
    "sitemap_health",
    "top_url_inspection",
    "weekly_dynamics",
]
