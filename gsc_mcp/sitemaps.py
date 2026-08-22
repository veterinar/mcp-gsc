"""Read-only sitemap surface: list and detail only.

No submit or delete operations exist in this module. Outputs normalize
submitted/lastDownloaded timestamps, isPending, isSitemapsIndex, type,
contents (indexed counts, errors, warnings) and carry explicit source,
site and completeness context.
"""

from __future__ import annotations

from typing import Any

from googleapiclient.errors import HttpError

from . import client
from .models import SitemapRead

_SITEMAP_TYPES = (
    "NOT_SITEMAP",
    "URL_LIST",
    "SITEMAP",
    "RSS_FEED",
    "ATOM_FEED",
    "PATTERN_SITEMAP",
    "OCEANFRONT",
)

_CAVEAT = (
    "Read-only sitemap metadata from Google Search Console; submitted and "
    "downloaded timestamps reflect Google's processing, not real time."
)


class SitemapsError(Exception):
    """Raised for invalid sitemap read parameters or provider errors."""


def _bool_or_none(value: Any) -> bool | None:
    """Preserve an explicit boolean; None only when the field is absent."""
    if isinstance(value, bool):
        return value
    return None


def _iso_or_none(value: Any) -> str | None:
    if isinstance(value, str) and value:
        return value
    return None


def _int64_or_none(value: Any) -> int | None:
    """Accept non-negative int or numeric-string int64; normalize to int.

    Rejects bool, negative values, floats, and invalid strings (None).
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.isdigit():
            return int(stripped)
        return None
    return None


def _normalize_contents(contents: Any) -> list[dict]:
    out: list[dict] = []
    if not isinstance(contents, list):
        return out
    for item in contents:
        if not isinstance(item, dict):
            continue
        entry: dict = {}
        for key in ("type", "medium"):
            if isinstance(item.get(key), str):
                entry[key] = item[key]
        for key in ("submitted", "indexed"):
            value = _int64_or_none(item.get(key))
            if value is not None:
                entry[key] = value
        nested = item.get("stats") if isinstance(item.get("stats"), dict) else None
        if nested is not None:
            for key in ("errors", "warnings", "indexed", "submitted"):
                value = _int64_or_none(nested.get(key))
                if value is not None:
                    entry[f"{key}_count"] = value
        out.append(entry)
    return out


def _normalize_sitemap(item: Any, site_url: str) -> dict | None:
    if not isinstance(item, dict):
        return None
    path = item.get("path")
    if not isinstance(path, str) or not path:
        return None
    normalized: dict = {
        "source": "gsc",
        "site_url": site_url,
        "path": path,
        "is_sitemaps_index": _bool_or_none(item.get("isSitemapsIndex")),
        "is_pending": _bool_or_none(item.get("isPending")),
        "type": item.get("type") if item.get("type") in _SITEMAP_TYPES else None,
        "submitted": _iso_or_none(item.get("lastSubmitted")),
        "last_downloaded": _iso_or_none(item.get("lastDownloaded")),
        "errors": _int64_or_none(item.get("errors")) or 0,
        "warnings": _int64_or_none(item.get("warnings")) or 0,
        "contents": _normalize_contents(item.get("contents")),
    }
    return normalized


def list_sitemaps(read: SitemapRead) -> dict:
    """List sitemaps for a site, read-only, normalized evidence."""
    if not isinstance(read, SitemapRead):
        raise SitemapsError("read must be a validated SitemapRead")
    try:
        raw = client.sitemaps_list(read)
    except HttpError as exc:
        raise SitemapsError(
            client.read_only_error(exc, f"sitemaps.list {read.site_url}")
        ) from exc
    sitemap_list = raw.get("sitemap") if isinstance(raw, dict) else None
    items = [
        n
        for n in (
            _normalize_sitemap(i, read.site_url)
            for i in (sitemap_list if isinstance(sitemap_list, list) else [])
        )
        if n is not None
    ]
    issues = sum(
        (i["errors"] or 0) + (i["warnings"] or 0)
        for i in items
        if isinstance(i.get("errors"), (int, float))
        and isinstance(i.get("warnings"), (int, float))
    )
    return {
        "source": "gsc",
        "site_url": read.site_url,
        "returned_sitemaps": len(items),
        "completeness": {
            "status": "complete",
            "reasons": [] if items else ["no sitemaps returned for this property"],
        },
        "any_errors_or_warnings": issues > 0,
        "total_errors_and_warnings": issues,
        "caveat": _CAVEAT,
        "sitemaps": items,
    }


def get_sitemap(site_url: str, feed_uri: str) -> dict:
    """Fetch one sitemap's details (read-only sitemaps.get)."""
    read = SitemapRead(site_url=site_url)
    if not isinstance(feed_uri, str) or not feed_uri:
        raise SitemapsError("feed_uri must be a non-empty string")
    try:
        raw = client.sitemaps_get(read.site_url, feed_uri)
    except HttpError as exc:
        raise SitemapsError(
            client.read_only_error(exc, f"sitemaps.get {feed_uri}")
        ) from exc
    normalized = _normalize_sitemap(raw, read.site_url)
    if normalized is None:
        return {
            "source": "gsc",
            "site_url": read.site_url,
            "feed_uri": feed_uri,
            "completeness": {"status": "partial", "reasons": ["no sitemap payload"]},
            "caveat": _CAVEAT,
            "sitemap": None,
        }
    return {
        "source": "gsc",
        "site_url": read.site_url,
        "feed_uri": feed_uri,
        "completeness": {"status": "complete", "reasons": []},
        "caveat": _CAVEAT,
        "sitemap": normalized,
    }


__all__ = [
    "SitemapsError",
    "get_sitemap",
    "list_sitemaps",
]
