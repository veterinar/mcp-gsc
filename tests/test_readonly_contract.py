"""Compact deterministic read-only contract tests for the gsc_mcp package.

stdlib unittest only. No network, credentials, browser, sleeps, xfail or
write-provider mocks: gsc_mcp.client._service is pinned to a MagicMock,
which only ever serves read replies the test itself provides.
"""

from __future__ import annotations

import json
import os
import pathlib
import tempfile
import unittest
from unittest.mock import MagicMock, patch

# Fail-closed auth env BEFORE importing the package.
_CONFIG_DIR = tempfile.mkdtemp(prefix="gsc-readonly-tests-")
os.environ["GSC_CONFIG_DIR"] = _CONFIG_DIR
os.environ["GSC_SKIP_OAUTH"] = "true"
os.environ.pop("GSC_CREDENTIALS_PATH", None)
os.environ.pop("GOOGLE_APPLICATION_CREDENTIALS", None)

from pydantic import ValidationError  # noqa: E402

import gsc_mcp  # noqa: E402
import gsc_mcp.analytics as analytics  # noqa: E402
import gsc_mcp.auth as auth  # noqa: E402
import gsc_mcp.client as client  # noqa: E402
import gsc_mcp.inspection as inspection  # noqa: E402
import gsc_mcp.sitemaps as sitemaps_mod  # noqa: E402
import gsc_mcp.workflows as workflows  # noqa: E402
from gsc_mcp.models import (  # noqa: E402
    DATA_STATES,
    DIMENSIONS,
    FILTER_OPERATORS,
    DateRange,
    FilterGroup,
    SearchAnalyticsFilter,
    SearchAnalyticsQuery,
    SitemapRead,
    UrlInspection,
)
from gsc_mcp.server import mcp  # noqa: E402

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
READONLY_SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"
SITE = "https://example.com/"

EXPECTED_TOOLS = {
    "gsc_get_capabilities", "gsc_list_properties", "gsc_get_site_details",
    "gsc_search_analytics", "gsc_compare_periods", "gsc_inspect_url",
    "gsc_inspect_urls", "gsc_list_sitemaps", "gsc_get_sitemap",
    "gsc_weekly_dynamics", "gsc_page_queries", "gsc_losing_pages",
    "gsc_ctr_drops", "gsc_position_opportunities", "gsc_query_cannibalization",
    "gsc_top_url_inspection", "gsc_sitemap_health", "gsc_sxo_evidence",
}


def _sa_query(**kw) -> SearchAnalyticsQuery:
    kw.setdefault("site_url", SITE)
    kw.setdefault("start_date", "2026-01-01")
    kw.setdefault("end_date", "2026-01-07")
    return SearchAnalyticsQuery(**kw)


def _run_async(coro):
    import asyncio
    return asyncio.run(coro)


def _patch_client_service(service: MagicMock):
    """Pin the service factory; a MagicMock cannot perform provider writes."""
    return patch.object(client, "_service", return_value=service)


def _sa_service(pages: list[dict]):
    """Read reply list; call i returns pages[i] (last one repeats)."""
    service = MagicMock()
    execute = service.searchanalytics().query().execute
    execute.side_effect = list(pages) + [pages[-1]] * 20
    return service


def _inspection_result(verdict="PASS", google=None, user=None):
    return {
        "inspectionResult": {
            "indexStatusResult": {
                "verdict": verdict,
                "coverageState": "Indexed",
                "googleCanonical": google,
                "userCanonical": user,
                "lastCrawlTime": "2026-01-02T03:04:05Z",
                "crawledAs": "DESKTOP",
            },
        },
    }


def _inspection_service():
    """Read-only inspection mock: per-URL execute replies keyed off the
    request body handed to inspect(). /b URLs fail like a provider error."""
    service = MagicMock()

    def inspect_side_effect(body=None, **_):
        mock = MagicMock()
        url = (body or {}).get("inspectionUrl", "")
        if url.endswith("/b"):
            mock.execute.side_effect = RuntimeError("boom " + url)
        else:
            mock.execute.return_value = _inspection_result(
                google=url, user=url
            )
        return mock

    service.urlInspection().index().inspect.side_effect = inspect_side_effect
    return service


class ToolSurfaceTests(unittest.TestCase):
    def test_exact_readonly_scope_singleton(self):
        self.assertEqual(gsc_mcp.READONLY_SCOPE, READONLY_SCOPE)
        self.assertEqual([READONLY_SCOPE], [gsc_mcp.READONLY_SCOPE])

    def test_exact_18_tool_names_and_annotations(self):
        tools = _run_async(mcp.list_tools())
        self.assertEqual(len(tools), 18)
        self.assertEqual({t.name for t in tools}, EXPECTED_TOOLS)
        for tool in tools:
            ann = tool.annotations
            self.assertTrue(ann.readOnlyHint, tool.name)
            self.assertIs(ann.destructiveHint, False, tool.name)
            self.assertTrue(ann.idempotentHint, tool.name)

    def test_forbidden_tools_and_tokens_absent(self):
        tools = _run_async(mcp.list_tools())
        names = {t.name for t in tools}
        forbidden_names = {
            "add_site", "delete_site", "submit_sitemap", "delete_sitemap",
            "manage_sitemaps", "reauthenticate", "run_oauth", "delete_token",
        }
        self.assertFalse(names & forbidden_names)
        forbidden_tokens = [
            "orderBy", "searchType",
            ".sites().add(", ".sites().delete(",
            ".sitemaps().submit(", ".sitemaps().delete(",
            "InstalledAppFlow", "run_local_server", "delete_credentials",
            "InputFlow",
        ]
        # Contract scan excludes tests; gsc_server.py shim imports no flow.
        for path in sorted(REPO_ROOT.rglob("*.py")):
            relative = path.relative_to(REPO_ROOT)
            if any(part in {"tests", ".venv", ".git", "build", "dist"} for part in relative.parts):
                continue
            text = path.read_text(encoding="utf-8")
            for token in forbidden_tokens:
                self.assertNotIn(token, text, f"{token} found in {path}")


class ModelTests(unittest.TestCase):
    def test_query_request_documented_fields_only(self):
        q = _sa_query(
            dimensions=["query", "page"],
            data_state="final",
            type="news",
            aggregation_type="byPage",
            dimension_filter_groups=[FilterGroup(filters=[
                SearchAnalyticsFilter(
                    dimension="page", operator="equals", expression="/a"
                )
            ])],
        )
        body = q.to_api_request()
        self.assertEqual(
            set(body),
            {"startDate", "endDate", "type", "dataState", "aggregationType",
             "rowLimit", "startRow", "dimensions", "dimensionFilterGroups"},
        )
        self.assertNotIn("orderBy", body)
        self.assertNotIn("searchType", body)
        group = body["dimensionFilterGroups"][0]
        self.assertEqual(body["dimensions"], ["QUERY", "PAGE"])
        self.assertEqual(body["type"], "NEWS")
        self.assertEqual(body["dataState"], "FINAL")
        self.assertEqual(body["aggregationType"], "BY_PAGE")
        self.assertEqual(group["groupType"], "AND")
        self.assertEqual(
            group["filters"],
            [{"dimension": "PAGE", "operator": "EQUALS", "expression": "/a"}],
        )
        self.assertEqual(body["rowLimit"], 1000)

    def test_hour_dimension_requires_hourly_data(self):
        with self.assertRaises(ValidationError):
            _sa_query(dimensions=["hour"])
        body = _sa_query(dimensions=["hour"], data_state="hourly_all").to_api_request()
        self.assertEqual(body["dimensions"], ["HOUR"])
        self.assertEqual(body["dataState"], "HOURLY_ALL")

    def test_query_rejects_extra_field(self):
        with self.assertRaises(ValidationError):
            _sa_query(orderBy="clicks")

    def test_query_rejects_bad_dates_and_order(self):
        for bad in ("2026-1-1", "20260101", "not-a-date", "2026-02-30"):
            with self.assertRaises(ValidationError):
                DateRange(start_date=bad, end_date="2026-01-07")
        with self.assertRaises(ValidationError):
            DateRange(start_date="2026-01-08", end_date="2026-01-07")

    def test_query_rejects_bad_values(self):
        cases = [
            {"dimensions": ["nope"]},
            {"dimensions": ["query", "query"]},
            {"type": "shopping"},
            {"data_state": "draft"},
            {"aggregation_type": "byKeyword"},
            {"row_limit": 0},
            {"row_limit": 25001},
            {"start_row": -1},
            {"site_url": "ftp://example.com"},
        ]
        for kw in cases:
            with self.assertRaises(ValidationError, msg=repr(kw)):
                _sa_query(**kw)
        self.assertEqual(len(set(DATA_STATES) & {"final", "all"}), 2)
        self.assertNotIn("date", ("country", "device"))
        self.assertIn("date", DIMENSIONS)

    def test_filter_and_inspection_models_strict(self):
        with self.assertRaises(ValidationError):
            SearchAnalyticsFilter(
                dimension="hour", operator="equals", expression="x"
            )
        with self.assertRaises(ValidationError):
            SearchAnalyticsFilter(
                dimension="country", operator="between", expression="US"
            )
        self.assertEqual(FILTER_OPERATORS[0], "equals")
        with self.assertRaises(ValidationError):
            _sa_query(dimension_filter_groups=[
                FilterGroup(filters=[SearchAnalyticsFilter(
                    dimension="page", expression="/a"
                )]),
                FilterGroup(filters=[SearchAnalyticsFilter(
                    dimension="page", expression="/b"
                )]),
            ])
        with self.assertRaises(ValidationError):
            UrlInspection(
                site_url=SITE, inspection_url="notaurl", language_code="en"
            )
        with self.assertRaises(ValidationError):
            UrlInspection(site_url=SITE, inspection_url="https://a/", extra=1)
        with self.assertRaises(ValidationError):
            SitemapRead(site_url="sc-domain:", surprise=True)


class AuthTests(unittest.TestCase):
    def test_fail_closed_without_revealing_paths(self):
        with patch.object(auth, "_getenv_path", return_value=None):
            with self.assertRaises(RuntimeError) as ctx:
                auth.get_readonly_credentials()
        msg = str(ctx.exception)
        self.assertIn("read-only", msg)
        self.assertNotIn(_CONFIG_DIR, msg)
        self.assertNotIn("token.json/", msg)

    def test_fail_closed_on_excess_scopes(self):
        creds = MagicMock()
        creds.scopes = [READONLY_SCOPE, "https://www.googleapis.com/auth/webmasters"]
        with patch.object(auth, "_skip_oauth", return_value=False), \
                patch.object(auth, "_load_cached_oauth_token", return_value=creds), \
                patch.object(auth, "_load_service_account", return_value=None):
            with self.assertRaises(RuntimeError):
                auth.get_readonly_credentials()

    def test_service_account_skips_oauth_and_uses_exact_scope(self):
        service = MagicMock()
        service.scopes = [READONLY_SCOPE]
        with patch.object(auth, "_load_service_account", return_value=service), \
                patch.object(auth, "_load_cached_oauth_token") as cached:
            self.assertIs(auth.get_readonly_credentials(), service)
            cached.assert_not_called()


class AnalyticsTests(unittest.TestCase):
    def test_envelope_fields_and_first_incomplete_date(self):
        meta = {"responseMetadata": {"firstIncompleteDate": "2026-01-06"}}
        service = _sa_service([{"rows": [
            {"keys": ["a"], "clicks": 3, "impressions": 9, "ctr": 0.33, "position": 2.0},
        ], "responseMetadata": meta["responseMetadata"]}])
        with _patch_client_service(service):
            out = analytics.run_search_analytics(_sa_query(), max_rows=10)
        self.assertEqual(out["source"], "gsc")
        self.assertEqual(out["timezone"], "America/Los_Angeles")
        self.assertEqual(out["data_state"], "all")
        self.assertEqual(out["first_incomplete_date"], "2026-01-06")
        self.assertEqual(out["completeness"]["status"], "incomplete_data")
        self.assertIn("top rows", out["caveat"])

    def test_pagination_uses_row_limit_and_envelope(self):
        page1 = {"rows": [{"keys": [f"q{i}"], "clicks": 1, "impressions": 2,
                           "ctr": 0.5, "position": 3.0} for i in range(2)]}
        page2 = {"rows": [{"keys": ["q9"], "clicks": 4, "impressions": 8,
                           "ctr": 0.5, "position": 5.0}]}
        service = _sa_service([page1, page2])
        q = _sa_query(row_limit=2)
        with _patch_client_service(service):
            out = analytics.run_search_analytics(q, max_rows=3)
        bodies = [
            c.kwargs["body"]
            for c in service.searchanalytics().query.call_args_list
            if "body" in c.kwargs
        ]
        self.assertEqual(bodies[0]["rowLimit"], 2)
        self.assertEqual(bodies[1]["startRow"], 2)
        self.assertEqual(out["returned_rows"], 3)
        self.assertEqual(out["next_start_row"], 3)
        self.assertEqual(out["completeness"]["status"], "partial")
        self.assertEqual(out["totals"]["basis"], "returned rows only")

    def test_pagination_advances_by_raw_rows_when_normalization_drops_row(self):
        page1 = {"rows": [
            {"keys": ["q1"], "clicks": 1, "impressions": 2, "ctr": 0.5, "position": 3.0},
            "not-a-dict",
        ]}
        page2 = {"rows": [
            {"keys": ["q2"], "clicks": 4, "impressions": 8, "ctr": 0.5, "position": 5.0},
        ]}
        service = _sa_service([page1, page2])
        q = _sa_query(row_limit=2)
        with _patch_client_service(service):
            out = analytics.run_search_analytics(q, max_rows=2)
        bodies = [
            c.kwargs["body"]
            for c in service.searchanalytics().query.call_args_list
            if "body" in c.kwargs
        ]
        self.assertEqual(len(bodies), 2)
        self.assertEqual(bodies[0]["startRow"], 0)
        self.assertEqual(bodies[1]["startRow"], 2)
        self.assertEqual([r["keys"][0] for r in out["rows"]], ["q1", "q2"])
        self.assertEqual(out["returned_rows"], 2)
        self.assertEqual(out["next_start_row"], 3)
        self.assertEqual(out["completeness"]["status"], "partial")

    def test_weighted_position_totals(self):
        service = _sa_service([{"rows": [
            {"keys": ["a"], "clicks": 10, "impressions": 100, "ctr": 0.1, "position": 2.0},
            {"keys": ["b"], "clicks": 5, "impressions": 100, "ctr": 0.05, "position": 8.0},
        ]}])
        with _patch_client_service(service):
            out = analytics.run_search_analytics(_sa_query(), max_rows=10)
        totals = out["totals"]
        self.assertEqual(totals["clicks"], 15)
        self.assertEqual(totals["impressions"], 200)
        self.assertAlmostEqual(totals["ctr"], 0.075)
        self.assertAlmostEqual(totals["avg_position"], 5.0)

    def test_compare_periods_current_minus_previous(self):
        prev = {"rows": [{"keys": ["k"], "clicks": 100, "impressions": 1000,
                          "ctr": 0.10, "position": 6.0}]}
        cur = {"rows": [{"keys": ["k"], "clicks": 120, "impressions": 1000,
                         "ctr": 0.12, "position": 5.5},
                        {"keys": ["new"], "clicks": 1, "impressions": 1,
                         "ctr": 1.0, "position": 1.0}]}
        service = _sa_service([prev, cur])
        previous = _sa_query(start_date="2025-12-01", end_date="2025-12-07")
        current = _sa_query()
        with _patch_client_service(service):
            out = analytics.compare_periods(previous=previous, current=current)
        self.assertEqual(out["change_semantics"], "current_minus_previous")
        row = next(r for r in out["rows"] if r["keys"] == ["k"])
        self.assertEqual(row["clicks_delta"], 20)
        self.assertEqual(row["present_in"], "both")
        self.assertTrue(row["position_improved"])
        self.assertEqual(out["summary"]["clicks_delta"], 21)
        self.assertEqual(
            out["summary"]["clicks_pct_change"]["value"], 21.0
        )

    def test_pct_change_from_zero_is_null_with_reason(self):
        prev = {"rows": [{"keys": ["k"], "clicks": 0, "impressions": 0,
                          "ctr": 0.0, "position": 3.0}]}
        cur = {"rows": [{"keys": ["k"], "clicks": 5, "impressions": 10,
                         "ctr": 0.5, "position": 3.0}]}
        service = _sa_service([prev, cur])
        with _patch_client_service(service):
            out = analytics.compare_periods(
                previous=_sa_query(start_date="2025-12-01", end_date="2025-12-07"),
                current=_sa_query(),
            )
        summary = out["summary"]
        self.assertIsNone(summary["impressions_pct_change"]["value"])
        self.assertIn("zero", summary["impressions_pct_change"]["reason"])
        row = out["rows"][0]
        self.assertIsNone(row["impressions_pct_change"]["value"])

    def test_max_rows_validation(self):
        for bad in (0, -1, 50001):
            with self.assertRaises(analytics.AnalyticsError):
                analytics.run_search_analytics(_sa_query(), max_rows=bad)

    def test_workflow_compare_periods_bounded_max_rows(self):
        with patch.object(analytics, "compare_periods") as cmp_mock:
            cmp_mock.return_value = {"rows": []}
            workflows.weekly_dynamics(SITE, end_date="2026-01-07", row_limit=100)
            cmp_mock.assert_called_once()
            self.assertEqual(cmp_mock.call_args.kwargs["max_rows"], 100)
            cmp_mock.reset_mock()
            workflows.losing_pages(SITE, end_date="2026-01-07", row_limit=200)
            self.assertEqual(cmp_mock.call_args.kwargs["max_rows"], 200)
            cmp_mock.reset_mock()
            workflows.ctr_drops(SITE, end_date="2026-01-07", row_limit=200)
            self.assertEqual(cmp_mock.call_args.kwargs["max_rows"], 200)
            cmp_mock.reset_mock()
            # row_limit above MAX_WORKFLOW_ROWS is clamped, not expanded.
            workflows.weekly_dynamics(SITE, end_date="2026-01-07", row_limit=5000)
            self.assertEqual(
                cmp_mock.call_args.kwargs["max_rows"], workflows.MAX_WORKFLOW_ROWS
            )


class InspectionTests(unittest.TestCase):
    def test_single_inspection_flattens_nested_index_status(self):
        service = MagicMock()
        service.urlInspection().index().inspect().execute.return_value = (
            _inspection_result(google="https://example.com/a",
                               user="https://example.com/a")
        )
        model = UrlInspection(site_url=SITE, inspection_url="https://example.com/a")
        with _patch_client_service(service):
            out = inspection.inspect_url(model)
        self.assertEqual(out["verdict"], "PASS")
        self.assertEqual(out["index_status"]["coverage_state"], "Indexed")
        self.assertIs(out["canonical"]["discrepancy"], False)
        self.assertIn("indexStatusResult", out["evidence"])
        body = service.urlInspection().index().inspect.call_args.kwargs["body"]
        self.assertEqual(
            set(body), {"siteUrl", "inspectionUrl", "languageCode"}
        )

    def test_batch_ordered_partial_failures(self):
        service = _inspection_service()
        urls = [f"https://example.com/{c}" for c in "abc"]
        models = [UrlInspection(site_url=SITE, inspection_url=u) for u in urls]
        with _patch_client_service(service):
            out = _run_async(inspection.inspect_urls(models, concurrency=2, item_timeout=5))
        self.assertEqual(
            [r["inspection_url"] for r in out["results"]], urls
        )
        self.assertEqual(out["completeness"], "partial")
        self.assertEqual(out["succeeded"], 2)
        self.assertEqual(out["failed"], 1)
        failed = next(r for r in out["results"] if r["status"] == "failed")
        self.assertIn("https://example.com/b", failed["error"])

    def test_batch_validation(self):
        models = [UrlInspection(site_url=SITE, inspection_url=f"https://e.com/{i}")
                  for i in range(101)]
        with self.assertRaises(inspection.InspectionError):
            _run_async(inspection.inspect_urls(models))
        one = models[:1]
        for bad_kw in ({"concurrency": 0}, {"concurrency": 9},
                       {"item_timeout": 0}, {"item_timeout": 31}):
            with self.assertRaises(inspection.InspectionError, msg=repr(bad_kw)):
                _run_async(inspection.inspect_urls(one, **bad_kw))
        dup = [one[0], one[0]]
        with self.assertRaises(inspection.InspectionError):
            _run_async(inspection.inspect_urls(dup))


class SitemapTests(unittest.TestCase):
    def _list_payload(self):
        return {"sitemap": [{
            "path": "https://example.com/sitemap.xml",
            "isPending": True,
            "isSitemapsIndex": False,
            "type": "xmlSitemap",
            "submitted": "2026-01-01T00:00:00Z",
            "lastDownloaded": "2026-01-02T00:00:00Z",
            "errors": 2,
            "warnings": 1,
            "contents": [{"type": "web", "submitted": 500, "indexed": 400}],
        }]}

    def test_list_normalization(self):
        service = MagicMock()
        service.sitemaps().list().execute.return_value = self._list_payload()
        with _patch_client_service(service):
            out = sitemaps_mod.list_sitemaps(SitemapRead(site_url=SITE))
        s = out["sitemaps"][0]
        self.assertEqual(out["returned_sitemaps"], 1)
        self.assertTrue(s["is_pending"])
        self.assertEqual(s["errors"], 2)
        self.assertEqual(s["warnings"], 1)
        self.assertEqual(s["last_downloaded"], "2026-01-02T00:00:00Z")
        self.assertEqual(s["contents"][0]["indexed"], 400)
        self.assertTrue(out["any_errors_or_warnings"])
        self.assertTrue(out["completeness"]["status"], "complete")

    def test_get_normalization(self):
        service = MagicMock()
        payload = dict(self._list_payload()["sitemap"][0])
        payload["isSitemapsIndex"] = False
        service.sitemaps().get().execute.return_value = payload
        with _patch_client_service(service):
            out = sitemaps_mod.get_sitemap(SITE, "https://example.com/sitemap.xml")
        self.assertEqual(out["completeness"]["status"], "complete")
        self.assertEqual(out["sitemap"]["path"], "https://example.com/sitemap.xml")
        self.assertIs(out["sitemap"]["is_sitemaps_index"], False)
        absent = dict(self._list_payload()["sitemap"][0])
        del absent["isSitemapsIndex"]
        service.sitemaps().get().execute.return_value = absent
        with _patch_client_service(service):
            out = sitemaps_mod.get_sitemap(SITE, "https://example.com/sitemap.xml")
        self.assertIsNone(out["sitemap"]["is_sitemaps_index"])


class WorkflowTests(unittest.TestCase):
    def test_page_queries_sends_structured_page_filter(self):
        service = _sa_service([{"rows": [
            {"keys": ["kw"], "clicks": 1, "impressions": 2, "ctr": 0.5, "position": 3.0}
        ]}])
        with _patch_client_service(service):
            out = workflows.page_queries(
                SITE, page="https://example.com/a",
                start_date="2026-01-01", end_date="2026-01-07",
            )
        body = service.searchanalytics().query.call_args.kwargs["body"]
        groups = body["dimensionFilterGroups"]
        self.assertEqual(groups[0]["groupType"], "AND")
        self.assertEqual(groups[0]["filters"][0]["dimension"], "PAGE")
        self.assertEqual(groups[0]["filters"][0]["expression"],
                         "https://example.com/a")
        self.assertEqual(out["page_filter"], "https://example.com/a")
        self.assertEqual(out["workflow"], "page_queries")

    def test_losing_pages_filters_negative_clicks_delta(self):
        prev = {"rows": [
            {"keys": ["/down"], "clicks": 50, "impressions": 500, "ctr": 0.1, "position": 5.0},
            {"keys": ["/up"], "clicks": 10, "impressions": 100, "ctr": 0.1, "position": 5.0},
            {"keys": ["/tiny"], "clicks": 1, "impressions": 10, "ctr": 0.1, "position": 5.0},
        ]}
        cur = {"rows": [
            {"keys": ["/down"], "clicks": 20, "impressions": 500, "ctr": 0.04, "position": 5.0},
            {"keys": ["/up"], "clicks": 30, "impressions": 100, "ctr": 0.3, "position": 5.0},
        ]}
        service = _sa_service([prev, cur])
        with _patch_client_service(service):
            out = workflows.losing_pages(SITE, end_date="2026-01-07",
                                         min_previous_clicks=5)
        self.assertEqual([r["keys"] for r in out["losers"]], [["/down"]])
        self.assertEqual(out["workflow"], "losing_pages")
        self.assertEqual(out["criteria"], "clicks_delta < 0 (current minus previous)")

    def test_position_bands(self):
        rows = {"rows": [
            {"keys": ["a", "/a"], "clicks": 1, "impressions": 50, "ctr": 0.02, "position": 5.0},
            {"keys": ["b", "/b"], "clicks": 1, "impressions": 40, "ctr": 0.02, "position": 15.0},
            {"keys": ["c", "/c"], "clicks": 1, "impressions": 60, "ctr": 0.02, "position": 1.0},
            {"keys": ["d", "/d"], "clicks": 1, "impressions": 30, "ctr": 0.02, "position": 25.0},
        ]}
        service = _sa_service([rows])
        with _patch_client_service(service):
            out = workflows.position_opportunities(
                SITE, start_date="2026-01-01", end_date="2026-01-07")
        self.assertEqual(out["bands"], {"4-10": 1, "11-20": 1})
        self.assertEqual(out["bands_detail"]["4-10"][0]["keys"], ["a", "/a"])
        self.assertEqual(out["bands_detail"]["11-20"][0]["keys"], ["b", "/b"])
        self.assertIn("completeness", out["result_meta"])

    def test_cannibalization(self):
        rows = {"rows": [
            {"keys": ["dup", "/one"], "clicks": 1, "impressions": 10, "ctr": 0.1, "position": 8.0},
            {"keys": ["dup", "/two"], "clicks": 1, "impressions": 10, "ctr": 0.1, "position": 4.0},
            {"keys": ["solo", "/s"], "clicks": 1, "impressions": 10, "ctr": 0.1, "position": 4.0},
        ]}
        service = _sa_service([rows])
        with _patch_client_service(service):
            out = workflows.query_cannibalization(
                SITE, start_date="2026-01-01", end_date="2026-01-07")
        self.assertEqual(out["returned_queries"], 1)
        entry = out["cannibalized_queries"][0]
        self.assertEqual(entry["query"], "dup")
        self.assertEqual([p["page"] for p in entry["pages"]], ["/two", "/one"])

    def test_sitemap_health(self):
        service = MagicMock()
        service.sitemaps().list().execute.return_value = {"sitemap": [
            {"path": "https://example.com/ok.xml", "errors": 0, "warnings": 0},
            {"path": "https://example.com/bad.xml", "errors": 3, "warnings": 0,
             "isPending": True},
        ]}
        with _patch_client_service(service):
            out = workflows.sitemap_health(SITE)
        self.assertEqual(out["status"], "issues_found")
        self.assertEqual(out["unhealthy_sitemaps"], 1)
        self.assertEqual(out["pending_sitemaps"], 1)
        self.assertEqual(out["returned_sitemaps"], 2)


class ServerToolTests(unittest.TestCase):
    def test_tools_return_dict_and_errors_bounded(self):
        import gsc_mcp.server as server

        service = MagicMock()
        service.sites().list().execute.return_value = {"siteEntry": [
            {"siteUrl": "sc-domain:example.com", "permissionLevel": "siteFullUser"}
        ]}
        with _patch_client_service(service):
            caps = server.gsc_get_capabilities()
            listed = server.gsc_list_properties()
        self.assertIsInstance(caps, dict)
        self.assertEqual(len(caps["tools"]), 18)
        self.assertEqual(caps["scope"], [READONLY_SCOPE])
        self.assertEqual(listed["returned_properties"], 1)
        self.assertEqual(listed["sites"][0]["site_url"], "sc-domain:example.com")
        # Bounded error path: no service available, message capped at 500.
        result = server.gsc_get_site_details(site_url="ftp://bad")
        self.assertIsInstance(result, dict)
        self.assertIs(result["ok"], False)
        self.assertLessEqual(len(result["error"]), 500)

    def test_bad_input_returns_bounded_error_dict(self):
        import gsc_mcp.server as server

        result = server.gsc_search_analytics(
            site_url=SITE, start_date="2026-13-01", end_date="2026-01-07"
        )
        self.assertIs(result["ok"], False)
        self.assertLessEqual(len(result["error"]), 500)
        batch = _run_async(server.gsc_inspect_urls(SITE, []))  # 0 urls
        self.assertIs(batch["ok"], False)

    def test_inspect_urls_batch_ordered(self):
        import gsc_mcp.server as server

        service = _inspection_service()
        urls = ["https://example.com/a", "https://example.com/b",
                "https://example.com/c"]
        with _patch_client_service(service):
            out = _run_async(
                server.gsc_inspect_urls(SITE, urls, concurrency=3, item_timeout=5)
            )
        self.assertEqual(
            [r["inspection_url"] for r in out["results"]], urls
        )
        self.assertEqual(out["completeness"], "partial")

    def test_async_tools_execute_through_fastmcp_call_path(self):
        import gsc_mcp.server as server

        async def scenario():
            def url_inspection_stub(model):
                return _inspection_result(
                    google=model.inspection_url, user=model.inspection_url
                )

            async def top_url_stub(*a, **k):
                return {"workflow": "top_url_inspection", "marker": "top"}

            async def evidence_stub(*a, **k):
                return {"workflow": "seo_sxo_evidence_pack", "marker": "evidence"}

            with patch.object(client, "url_inspection",
                              side_effect=url_inspection_stub):
                inspection_out = await server.mcp.call_tool(
                    "gsc_inspect_urls",
                    {"site_url": SITE, "inspection_urls": [SITE + "a"]},
                )
            with patch.object(workflows, "top_url_inspection", top_url_stub):
                top_out = await server.mcp.call_tool(
                    "gsc_top_url_inspection",
                    {"site_url": SITE, "start_date": "2026-01-01",
                     "end_date": "2026-01-07"},
                )
            with patch.object(workflows, "seo_sxo_evidence_pack",
                              evidence_stub):
                evidence_out = await server.mcp.call_tool(
                    "gsc_sxo_evidence",
                    {"site_url": SITE, "end_date": "2026-01-07"},
                )
            return inspection_out, top_out, evidence_out

        results = _run_async(scenario())
        parsed = [json.loads(r[0].text) for r in results]
        self.assertEqual(parsed[0]["requested"], 1)
        self.assertEqual(parsed[0]["succeeded"], 1)
        self.assertEqual(parsed[0]["failed"], 0)
        self.assertEqual(parsed[0]["completeness"], "complete")
        self.assertEqual(parsed[1]["marker"], "top")
        self.assertEqual(parsed[2]["marker"], "evidence")
        self.assertNotIn("asyncio.run", json.dumps(parsed))


class PostReviewRegressionTests(unittest.TestCase):
    """Deterministic regressions for post-review behaviors: row-limit capping,
    per-item inspection failure accounting, sitemap normalization typing, and
    evidence-pack nested comparison row bounds."""

    def test_effective_row_limit_caps_request_and_envelope(self):
        service = _sa_service([{"rows": []}])
        q = _sa_query(row_limit=100)
        with _patch_client_service(service):
            out = analytics.run_search_analytics(q, max_rows=3)
        sent = next(c for c in service.searchanalytics().query.call_args_list if "body" in c.kwargs)
        self.assertEqual(sent.kwargs["body"]["rowLimit"], 3)
        self.assertEqual(out["row_limit"], 3)

    def test_inspection_error_is_one_failed_batch_item(self):
        model_list = [
            UrlInspection(site_url=SITE, inspection_url=SITE + "/ok"),
            UrlInspection(site_url=SITE, inspection_url=SITE + "/bad"),
        ]

        def side_effect(model):
            if model.inspection_url.endswith("/bad"):
                raise inspection.InspectionError("bad item")
            return _inspection_result(
                google=model.inspection_url, user=model.inspection_url
            )

        with patch.object(client, "url_inspection", side_effect=side_effect):
            out = _run_async(
                inspection.inspect_urls(
                    model_list, concurrency=2, item_timeout=5
                )
            )
        self.assertEqual(out["completeness"], "partial")
        self.assertEqual(out["succeeded"], 1)
        self.assertEqual(out["failed"], 1)
        results = out["results"] if "results" in out else out["items"]
        by_url = {r.get("inspection_url"): r for r in results}
        bad = by_url[SITE + "/bad"]
        self.assertEqual(bad.get("status", bad.get("state")), "failed")

    def test_sitemap_discovery_schema_and_int64_normalization(self):
        payload = {
            "path": "https://example.com/sitemap.xml",
            "type": "SITEMAP",
            "lastSubmitted": "2026-01-01T00:00:00.000Z",
            "lastDownloaded": "2026-01-02T00:00:00.000Z",
            "errors": "2",
            "warnings": "1",
            "contents": [{"submitted": "500", "indexed": "400"}],
        }
        norm = sitemaps_mod._normalize_sitemap(payload, SITE)
        self.assertEqual(norm["type"], "SITEMAP")
        self.assertEqual(norm["submitted"], "2026-01-01T00:00:00.000Z")
        self.assertEqual(norm["last_downloaded"], "2026-01-02T00:00:00.000Z")
        for key in ("errors", "warnings"):
            self.assertIsInstance(norm[key], int, key)
        content = norm["contents"][0]
        for key in ("submitted", "indexed"):
            self.assertIsInstance(content[key], int, key)
        self.assertEqual(norm["errors"], 2)
        self.assertEqual(norm["warnings"], 1)
        self.assertEqual(content["submitted"], 500)
        self.assertEqual(content["indexed"], 400)

        bad = sitemaps_mod._normalize_sitemap(
            {
                "path": "https://example.com/sitemap.xml",
                "errors": True,
                "warnings": "-1",
                "contents": [{"submitted": 1.5, "indexed": "no"}],
            },
            SITE,
        )
        self.assertEqual(bad["errors"], 0)
        self.assertEqual(bad["warnings"], 0)
        bad_content = bad["contents"][0]
        self.assertNotIn("submitted", bad_content)
        self.assertNotIn("indexed", bad_content)

    def test_evidence_pack_bounds_nested_comparison_rows(self):
        async def top_url_stub(*a, **k):
            return {}

        rows = [{"page": f"https://example.com/p{i}"} for i in range(25)]
        previous = {"rows": list(rows), "marker": "previous"}
        current = {"rows": list(rows), "marker": "current"}
        comparison = {
            "rows": list(rows),
            "previous": previous,
            "current": current,
        }
        with patch.multiple(
            workflows,
            weekly_dynamics=lambda *a, **k: {"comparison": comparison},
            losing_pages=lambda *a, **k: {},
            ctr_drops=lambda *a, **k: {},
            position_opportunities=lambda *a, **k: {},
            query_cannibalization=lambda *a, **k: {},
            top_url_inspection=top_url_stub,
            sitemap_health=lambda *a, **k: {},
        ):
            out = _run_async(workflows.seo_sxo_evidence_pack(SITE, end_date="2026-01-14"))
        found = out["sections"]["weekly_dynamics"]["comparison"]
        self.assertEqual(len(found["rows"]), 20)
        self.assertEqual(len(found["previous"]["rows"]), 20)
        self.assertEqual(len(found["current"]["rows"]), 20)
        self.assertEqual(found["previous"]["marker"], "previous")
        self.assertEqual(found["current"]["marker"], "current")


class PackagingTests(unittest.TestCase):
    def test_entrypoint_shim_and_package_import(self):
        import gsc_server

        self.assertEqual(gsc_server.SCOPES, [READONLY_SCOPE])
        self.assertEqual(gsc_server.mcp, mcp)
        spec = pathlib.Path(REPO_ROOT, "pyproject.toml").read_text("utf-8")
        self.assertIn('mcp-gsc = "gsc_mcp.server:main"', spec)
        self.assertIn("gsc_server", spec)
        self.assertEqual(len(gsc_mcp.__version__.split(".")), 3)

    def test_version_line(self):
        self.assertEqual(gsc_mcp.__version__, "0.4.0")


if __name__ == "__main__":
    unittest.main()
