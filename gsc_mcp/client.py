"""Bounded read-only Google Search Console client.

Only read operations are implemented: searchanalytics.query,
urlInspection.index.inspect, sitemaps.list / sitemaps.get, sites.list / sites.get.
There is deliberately no method that could add/delete sites or sitemaps.
"""

from __future__ import annotations

import json

from googleapiclient.errors import HttpError
from googleapiclient.http import HttpRequest

from . import auth as _auth
from .models import SearchAnalyticsQuery, SitemapRead, UrlInspection

MAX_RESULTS_CAP = 25000  # Google's documented maximum rowLimit per request
DEFAULT_TIMEOUT_SECONDS = 30


def _execute_readonly(request: HttpRequest) -> dict:
    """Execute a single read request with bounded retries.

    The per-call timeout is enforced at the httplib2 transport layer
    (see auth.get_gsc_service); HttpRequest.execute has no timeout kwarg.
    """
    return request.execute(num_retries=2)


def _http_error_message(exc: HttpError) -> str:
    try:
        detail = json.loads(exc.content.decode("utf-8")).get("error", {}).get("message", "")
    except Exception:  # noqa: BLE001
        detail = ""
    return detail or str(exc)


def _not_found(exc: HttpError) -> bool:
    return exc.resp is not None and exc.resp.status == 404


def read_only_error(exc: HttpError, context: str) -> str:
    """Format an API error; detect attempted write scopes (403) for clarity."""
    status = exc.resp.status if exc.resp is not None else None
    if status == 404:
        return f"Error: resource not found for {context}"
    if status == 403:
        return (
            f"Error: permission denied for {context} "
            f"({_http_error_message(exc)}); this build is read-only "
            "(webmasters.readonly)"
        )
    return f"Error: {_http_error_message(exc)}"


def _service():
    return _auth.get_gsc_service()


# --- Read-only operations ----------------------------------------------------


def sites_list() -> dict:
    """List verified properties the credential can see (read-only)."""
    service = _service()
    return _execute_readonly(service.sites().list())


def sites_get(site_url: str) -> dict:
    """Fetch one property's permission-level details (read-only)."""
    service = _service()
    return _execute_readonly(service.sites().get(siteUrl=site_url))


def search_analytics(query: SearchAnalyticsQuery) -> dict:
    """Run a validated searchanalytics.query request body as-is."""
    service = _service()
    request = service.searchanalytics().query(
        siteUrl=query.site_url, body=query.to_api_request()
    )
    return _execute_readonly(request)


def sitemaps_list(read: SitemapRead) -> dict:
    """List sitemaps for a site (read-only)."""
    service = _service()
    return _execute_readonly(service.sitemaps().list(siteUrl=read.site_url))


def sitemaps_get(site_url: str, feed_uri: str) -> dict:
    """Fetch one sitemap's details (read-only)."""
    service = _service()
    return _execute_readonly(service.sitemaps().get(siteUrl=site_url, feedpath=feed_uri))


def url_inspection(inspection: UrlInspection) -> dict:
    """Inspect one URL (read-only; no live-test, which can be stateful/quota-heavy)."""
    service = _service()
    request = service.urlInspection().index().inspect(
        body={
            "siteUrl": inspection.site_url,
            "inspectionUrl": inspection.inspection_url,
            "languageCode": inspection.language_code,
        }
    )
    return _execute_readonly(request)


__all__ = [
    "DEFAULT_TIMEOUT_SECONDS",
    "MAX_RESULTS_CAP",
    "read_only_error",
    "search_analytics",
    "sitemaps_get",
    "sitemaps_list",
    "sites_get",
    "sites_list",
    "url_inspection",
]
