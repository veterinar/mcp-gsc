"""Search Analytics execution, normalization and period comparison.

Read-only. Uses the validated ``SearchAnalyticsQuery`` contract, normalizes
provider rows, wraps them in an evidence envelope, and provides bounded
pagination plus explicit ``current - previous`` comparisons.
"""

from __future__ import annotations

from typing import Any, Iterable

from googleapiclient.errors import HttpError

from . import client
from .client import MAX_RESULTS_CAP
from .models import SearchAnalyticsQuery

SOURCE_TIMEZONE = "America/Los_Angeles"
DEFAULT_MAX_ROWS = 5000
HARD_MAX_ROWS = 50000

ROW_LIMIT_CAVEAT = (
    "Google Search Console returns the top rows for the request, not a "
    "guaranteed exhaustive export; totals beyond returned rows are not "
    "included and low-volume rows may be missing."
)

_METRICS = ("clicks", "impressions", "ctr", "position")


class AnalyticsError(Exception):
    """Raised for invalid analytics execution parameters."""


def _metadata_fields(response: dict) -> dict:
    """Extract first_incomplete_date/hour when the provider supplies them."""
    meta = response.get("responseMetadata") or {}
    out: dict = {}
    if not isinstance(meta, dict):
        return out
    for source_key, out_key in (
        ("firstIncompleteDate", "first_incomplete_date"),
        ("first_incomplete_date", "first_incomplete_date"),
        ("firstIncompleteHour", "first_incomplete_hour"),
        ("first_incomplete_hour", "first_incomplete_hour"),
    ):
        value = meta.get(source_key)
        if isinstance(value, str) and value:
            out[out_key] = value
    return out


def _num(value: Any) -> float | int | None:
    """Coerce a provider metric to int/float without inventing values."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return value
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return int(f) if f.is_integer() else f


def _normalize_row(row: dict, dimensions: list[str]) -> dict | None:
    if not isinstance(row, dict):
        return None
    keys = row.get("keys")
    if not isinstance(keys, list):
        keys = [None] * len(dimensions)
    # Pair keys with dimensions positionally; never fabricate values.
    norm_keys = [
        str(k) if isinstance(k, str) else None for k in list(keys)[: len(dimensions)]
    ]
    while len(norm_keys) < len(dimensions):
        norm_keys.append(None)
    normalized: dict = {"keys": norm_keys}
    for metric in _METRICS:
        value = _num(row.get(metric))
        normalized[metric] = value
    return normalized


def _row_key(normalized: dict) -> tuple:
    return tuple(normalized["keys"])


def _totals(rows: Iterable[dict]) -> dict:
    """Totals over the returned rows only.

    CTR is clicks/impressions; average position is impression-weighted
    (never an unweighted mean over rows). Rows lacking usable metrics are
    skipped rather than invented.
    """
    clicks = impressions = 0
    weighted_position_sum = 0.0
    impressions_with_position = 0
    for row in rows:
        row_clicks = row.get("clicks")
        row_impressions = row.get("impressions")
        row_position = row.get("position")
        if isinstance(row_clicks, (int, float)):
            clicks += row_clicks
        if isinstance(row_impressions, (int, float)):
            impressions += row_impressions
        if (
            isinstance(row_position, (int, float))
            and isinstance(row_impressions, (int, float))
            and row_impressions > 0
        ):
            weighted_position_sum += row_position * row_impressions
            impressions_with_position += row_impressions
    ctr = (clicks / impressions) if impressions else None
    avg_position = (
        (weighted_position_sum / impressions_with_position)
        if impressions_with_position
        else None
    )
    return {
        "basis": "returned rows only",
        "clicks": clicks,
        "impressions": impressions,
        "ctr": ctr,
        "avg_position": avg_position,
    }


def _validate_max_rows(max_rows: int) -> int:
    if not isinstance(max_rows, int) or isinstance(max_rows, bool):
        raise AnalyticsError("max_rows must be an integer")
    if max_rows < 1 or max_rows > HARD_MAX_ROWS:
        raise AnalyticsError(
            f"max_rows must be between 1 and {HARD_MAX_ROWS}, got {max_rows}"
        )
    return max_rows


def run_search_analytics(
    query: SearchAnalyticsQuery, max_rows: int = DEFAULT_MAX_ROWS
) -> dict:
    """Execute a validated query with bounded pagination.

    Never requests more than ``MAX_RESULTS_CAP`` (25,000) rows per API call.
    Returns an evidence envelope; pagination continues with ``next_start_row``
    when the provider may have more rows available.
    """
    if not isinstance(query, SearchAnalyticsQuery):
        raise AnalyticsError("query must be a validated SearchAnalyticsQuery")
    max_rows = _validate_max_rows(max_rows)

    per_request_limit = min(query.row_limit, MAX_RESULTS_CAP, max_rows)
    cursor = query.start_row
    rows: list[dict] = []
    truncated = False
    last_response: dict = {}
    remaining = max_rows

    while remaining > 0:
        page_limit = min(per_request_limit, remaining)
        page_query = query.model_copy(
            update={"row_limit": page_limit, "start_row": cursor}
        )
        try:
            response = client.search_analytics(page_query)
        except HttpError as exc:
            raise AnalyticsError(client.read_only_error(exc, "searchanalytics.query")) from exc
        last_response = response or {}
        page_rows = response.get("rows") or []
        normalized = [
            n
            for n in (_normalize_row(r, list(page_query.dimensions)) for r in page_rows)
            if n is not None
        ]
        rows.extend(normalized)
        raw_got = len(page_rows)
        kept = len(normalized)
        cursor += raw_got
        remaining -= kept
        if raw_got < page_limit:
            # Short page: the provider signalled no further rows.
            break
        if remaining <= 0:
            truncated = True
            break

    meta = _metadata_fields(last_response)
    incomplete = bool(meta)

    reasons: list[str] = []
    if truncated:
        reasons.append(
            "stopped at max_rows; more rows may be available via next_start_row"
        )
    if incomplete:
        reasons.append(
            "provider reported incomplete data (first_incomplete_date/hour within "
            "or before the requested end date)"
        )
    status = "complete" if not reasons else ("partial" if truncated else "incomplete_data")

    envelope: dict = {
        "source": "gsc",
        "site_url": query.site_url,
        "start_date": query.start_date,
        "end_date": query.end_date,
        "timezone": SOURCE_TIMEZONE,
        "type": query.type,
        "data_state": query.data_state,
        "aggregation_type": query.aggregation_type,
        "dimensions": list(query.dimensions),
        "start_row": query.start_row,
        "row_limit": per_request_limit,
        "returned_rows": len(rows),
        "requested_rows": max_rows,
        "next_start_row": cursor if truncated else None,
        "completeness": {"status": status, "reasons": reasons},
        "caveat": ROW_LIMIT_CAVEAT,
        "totals": _totals(rows),
        "rows": rows,
    }
    # Metadata is included only when the provider returned it.
    if meta:
        envelope["first_incomplete_date"] = meta.get("first_incomplete_date")
        envelope["first_incomplete_hour"] = meta.get("first_incomplete_hour")
    else:
        envelope["first_incomplete_date"] = None
        envelope["first_incomplete_hour"] = None
    return envelope


def _delta(current: float | int, previous: float | int) -> float | int:
    return current - previous


def _pct_change(
    current: float | int | None, previous: float | int | None, metric: str
) -> dict:
    if current is None or previous is None:
        return {"value": None, "reason": f"{metric} missing for one period"}
    if previous == 0:
        return {"value": None, "reason": f"previous {metric} was zero"}
    return {"value": (current - previous) / previous * 100.0}


def _metric_deltas(cur_row: dict, prev_row: dict) -> dict:
    out: dict = {}
    for metric in _METRICS:
        cur, prev = cur_row.get(metric), prev_row.get(metric)
        if cur is None or prev is None:
            out[f"{metric}_delta"] = None
            out[f"{metric}_pct_change"] = {
                "value": None,
                "reason": f"{metric} missing for one period",
            }
            continue
        out[f"{metric}_delta"] = _delta(cur, prev)
        out[f"{metric}_pct_change"] = _pct_change(cur, prev, metric)
    # Position semantics: a decrease is an improvement.
    cur_pos = cur_row.get("position")
    prev_pos = prev_row.get("position")
    if (
        isinstance(cur_pos, (int, float))
        and not isinstance(cur_pos, bool)
        and isinstance(prev_pos, (int, float))
        and not isinstance(prev_pos, bool)
    ):
        # Real boolean: False when position worsened or did not improve.
        out["position_improved"] = cur_pos < prev_pos
    else:
        out["position_improved"] = None
    return out


def _row_matches_dimensions(row: dict) -> bool:
    return isinstance(row, dict) and isinstance(row.get("keys"), list)


def compare_periods(
    previous: SearchAnalyticsQuery,
    current: SearchAnalyticsQuery,
    max_rows: int = DEFAULT_MAX_ROWS,
) -> dict:
    """Compare two validated queries; changes are always current - previous."""
    if previous.site_url != current.site_url:
        raise AnalyticsError("previous and current queries must target the same site_url")
    if list(previous.dimensions) != list(current.dimensions):
        raise AnalyticsError("previous and current queries must use the same dimensions")

    # Previous first, then current, per contract.
    previous_envelope = run_search_analytics(previous, max_rows=max_rows)
    current_envelope = run_search_analytics(current, max_rows=max_rows)

    prev_index = {
        _row_key(r): r for r in previous_envelope["rows"] if _row_matches_dimensions(r)
    }
    cur_index = {
        _row_key(r): r for r in current_envelope["rows"] if _row_matches_dimensions(r)
    }

    all_keys: list[tuple] = []
    for key in list(prev_index) + list(cur_index):
        if key not in all_keys:
            all_keys.append(key)

    comparison_rows: list[tuple] = []
    for key in all_keys:
        prev_row = prev_index.get(key)
        cur_row = cur_index.get(key)
        # Stable ordering: by current clicks desc, then key; None-safe.
        cur_clicks = cur_row.get("clicks") if cur_row else None
        sort_clicks = (
            cur_clicks
            if isinstance(cur_clicks, (int, float)) and not isinstance(cur_clicks, bool)
            else -1
        )
        sort_key = tuple((k is None, k or "") for k in key)
        comparison_rows.append((sort_clicks, sort_key, key, prev_row, cur_row))

    comparison_rows.sort(key=lambda item: (-item[0], item[1]))

    rows_out: list[dict] = []
    for _, _, key, prev_row, cur_row in comparison_rows:
        entry: dict = {
            "keys": list(key),
            "present_in": (
                "both"
                if prev_row and cur_row
                else ("current" if cur_row else "previous")
            ),
        }
        merged_prev = prev_row or {m: None for m in _METRICS}
        merged_cur = cur_row or {m: None for m in _METRICS}
        entry["previous"] = {m: merged_prev.get(m) for m in _METRICS}
        entry["current"] = {m: merged_cur.get(m) for m in _METRICS}
        entry.update(_metric_deltas(merged_cur, merged_prev))
        rows_out.append(entry)

    prev_totals = previous_envelope["totals"]
    cur_totals = current_envelope["totals"]
    summary: dict = {"change_semantics": "current_minus_previous"}
    for metric in ("clicks", "impressions"):
        p, c = prev_totals.get(metric), cur_totals.get(metric)
        summary[f"{metric}_previous"] = p
        summary[f"{metric}_current"] = c
        summary[f"{metric}_delta"] = (c - p) if (p is not None and c is not None) else None
        summary[f"{metric}_pct_change"] = _pct_change(c, p, metric)

    return {
        "source": "gsc",
        "site_url": current.site_url,
        "timezone": SOURCE_TIMEZONE,
        "change_semantics": "current_minus_previous",
        "position_semantics": "position_delta < 0 means improvement",
        "previous": previous_envelope,
        "current": current_envelope,
        "summary": summary,
        "rows": rows_out,
        "caveat": ROW_LIMIT_CAVEAT,
    }


__all__ = [
    "AnalyticsError",
    "DEFAULT_MAX_ROWS",
    "HARD_MAX_ROWS",
    "ROW_LIMIT_CAVEAT",
    "SOURCE_TIMEZONE",
    "compare_periods",
    "run_search_analytics",
]
