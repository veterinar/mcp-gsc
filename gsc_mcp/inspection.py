"""Read-only URL Inspection: single and bounded async batch.

Preserves input order, uses bounded concurrency (default 4, max 8) with
per-item timeouts (<= 30s), reports per-item failures, and never discards
successful results because one URL failed. Never requests a live test.
"""

from __future__ import annotations

import asyncio
from typing import Any, Iterable

from googleapiclient.errors import HttpError

from . import client
from .models import UrlInspection

MAX_URLS = 100
DEFAULT_CONCURRENCY = 4
MAX_CONCURRENCY = 8
MAX_ITEM_TIMEOUT = 30.0
DEFAULT_ITEM_TIMEOUT = 30.0

_STATUS_FIELDS = (
    "verdict",
    "coverageState",
    "robotsTxtState",
    "indexingState",
    "lastCrawlTime",
    "pageFetchState",
    "googleCanonical",
    "userCanonical",
    "crawledAs",
)


class InspectionError(Exception):
    """Raised for invalid inspection batch parameters."""


def _snake(name: str) -> str:
    return "".join(("_" + ch.lower()) if ch.isupper() else ch for ch in name).lstrip("_")


def _normalize_inspection_result(result: Any) -> dict:
    """Flatten inspectionResult.indexStatusResult fields (the canonical home
    of verdict/coverage/canonical data) and retain other evidence blocks."""
    out: dict = {}
    if not isinstance(result, dict):
        return out
    inspection_result = result.get("inspectionResult")
    if not isinstance(inspection_result, dict):
        return out
    index_status = inspection_result.get("indexStatusResult")
    # Canonical/verdict fields live inside indexStatusResult.
    if isinstance(index_status, dict):
        for source_key in _STATUS_FIELDS:
            if source_key in index_status:
                out[_snake(source_key)] = index_status[source_key]
    # Keep every other nested evidence block verbatim when present.
    for key in (
        "indexStatusResult",
        "mobileUsabilityResult",
        "richResultsResult",
        "ampResult",
        "structuredDataResult",
    ):
        value = inspection_result.get(key)
        if isinstance(value, dict):
            out[key] = value
    return out


def _canonical_discrepancy(normalized: dict) -> bool | None:
    """True when user and Google canonical differ; None when unavailable."""
    google = normalized.get("google_canonical")
    user = normalized.get("user_canonical")
    if google is None or user is None:
        return None
    return google != user


def inspect_url(inspection: UrlInspection) -> dict:
    """Inspect one URL (read-only, no live test)."""
    if not isinstance(inspection, UrlInspection):
        raise InspectionError("inspection must be a validated UrlInspection")
    try:
        raw = client.url_inspection(inspection)
    except HttpError as exc:
        raise InspectionError(
            client.read_only_error(exc, f"urlInspection {inspection.inspection_url}")
        ) from exc
    normalized = _normalize_inspection_result(raw)
    return {
        "source": "gsc",
        "site_url": inspection.site_url,
        "inspection_url": inspection.inspection_url,
        "canonical": {
            "google": normalized.get("google_canonical"),
            "user": normalized.get("user_canonical"),
            "discrepancy": _canonical_discrepancy(normalized),
        },
        "index_status": {
            "verdict": normalized.get("verdict"),
            "coverage_state": normalized.get("coverage_state"),
            "indexing_state": normalized.get("indexing_state"),
            "last_crawl_time": normalized.get("last_crawl_time"),
            "page_fetch_state": normalized.get("page_fetch_state"),
            "robots_txt_state": normalized.get("robots_txt_state"),
            "crawled_as": normalized.get("crawled_as"),
        },
        "verdict": normalized.get("verdict"),
        "evidence": {
            k: v for k, v in normalized.items()
            if k in {"indexStatusResult", "ampResult", "mobileUsabilityResult",
                     "richResultsResult", "structuredDataResult"}
        },
    }


async def _inspect_one(
    inspection: UrlInspection, timeout: float
) -> dict:
    loop = asyncio.get_running_loop()
    try:
        raw = await asyncio.wait_for(
            loop.run_in_executor(None, client.url_inspection, inspection),
            timeout=timeout,
        )
    except asyncio.TimeoutError:
        return {"status": "timeout", "error": f"inspection exceeded {timeout}s"}
    except HttpError as exc:
        return {
            "status": "failed",
            "error": client.read_only_error(exc, f"urlInspection {inspection.inspection_url}"),
        }
    except InspectionError as exc:
        return {"status": "failed", "error": f"Error: {exc}"}
    except Exception as exc:  # noqa: BLE001 - per-item failure, not batch
        return {"status": "failed", "error": f"Error: {exc}"}
    normalized = _normalize_inspection_result(raw)
    return {
        "status": "ok",
        "inspection_url": inspection.inspection_url,
        "canonical": {
            "google": normalized.get("google_canonical"),
            "user": normalized.get("user_canonical"),
            "discrepancy": _canonical_discrepancy(normalized),
        },
        "index_status": {
            "verdict": normalized.get("verdict"),
            "coverage_state": normalized.get("coverage_state"),
            "indexing_state": normalized.get("indexing_state"),
            "last_crawl_time": normalized.get("last_crawl_time"),
            "page_fetch_state": normalized.get("page_fetch_state"),
            "robots_txt_state": normalized.get("robots_txt_state"),
            "crawled_as": normalized.get("crawled_as"),
        },
        "verdict": normalized.get("verdict"),
    }


async def inspect_urls(
    inspections: Iterable[UrlInspection],
    concurrency: int = DEFAULT_CONCURRENCY,
    item_timeout: float = DEFAULT_ITEM_TIMEOUT,
) -> dict:
    """Batch-inspect 1..100 URLs, bounded, order-preserving, partial-tolerant."""
    items = list(inspections)
    if not (1 <= len(items) <= MAX_URLS):
        raise InspectionError(
            f"batch must contain between 1 and {MAX_URLS} URLs, got {len(items)}"
        )
    seen = {i.inspection_url for i in items}
    if len(seen) != len(items):
        raise InspectionError("inspection URLs must be unique")
    if not isinstance(concurrency, int) or isinstance(concurrency, bool):
        raise InspectionError("concurrency must be an integer")
    if not (1 <= concurrency <= MAX_CONCURRENCY):
        raise InspectionError(
            f"concurrency must be between 1 and {MAX_CONCURRENCY}, got {concurrency}"
        )
    if not isinstance(item_timeout, (int, float)) or isinstance(item_timeout, bool):
        raise InspectionError("item_timeout must be a number")
    if not (0 < float(item_timeout) <= MAX_ITEM_TIMEOUT):
        raise InspectionError(
            f"item_timeout must be > 0 and <= {MAX_ITEM_TIMEOUT}s, got {item_timeout}"
        )

    semaphore = asyncio.Semaphore(concurrency)

    async def bounded(index: int, inspection: UrlInspection) -> dict:
        async with semaphore:
            result = await _inspect_one(inspection, float(item_timeout))
        return {"index": index, "inspection_url": inspection.inspection_url, **result}

    tasks = [bounded(i, ins) for i, ins in enumerate(items)]
    results = await asyncio.gather(*tasks)
    ordered = sorted(results, key=lambda r: r["index"])

    succeeded = sum(1 for r in ordered if r["status"] == "ok")
    failed = len(ordered) - succeeded
    if succeeded == 0:
        completeness = "failed"
    elif failed:
        completeness = "partial"
    else:
        completeness = "complete"

    return {
        "source": "gsc",
        "site_url": items[0].site_url,
        "requested": len(ordered),
        "succeeded": succeeded,
        "failed": failed,
        "completeness": completeness,
        "concurrency": concurrency,
        "item_timeout_seconds": float(item_timeout),
        "results": ordered,
    }


__all__ = [
    "DEFAULT_CONCURRENCY",
    "DEFAULT_ITEM_TIMEOUT",
    "InspectionError",
    "MAX_CONCURRENCY",
    "MAX_ITEM_TIMEOUT",
    "MAX_URLS",
    "inspect_url",
    "inspect_urls",
]
