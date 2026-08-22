# PetDog read-only GSC MCP acceptance

Exact base: `b3f2ab829ebc8f8294440821b4d476d75b5edadd`.

## Required outcome

The fork is a production-ready, strictly read-only Google Search Console data
provider for PetDog SEO-SXO. It preserves local stdio operation, uses Google
Search Console as the source of truth, and returns compact JSON evidence that a
separate analytics layer can combine with Yandex Webmaster, Metrica, Plerdy and
RetailCRM.

## Binding criteria

1. **Physical read-only boundary.** OAuth requests only
   `https://www.googleapis.com/auth/webmasters.readonly`. No registered tool or
   reachable client method adds/deletes sites, submits/deletes sitemaps, changes
   Search Console state, deletes tokens, or starts an interactive authentication
   flow. Every exposed tool is annotated read-only and non-destructive.
2. **Strict contracts.** Tool inputs use strict Pydantic models. Dates are valid
   `YYYY-MM-DD` values with `start_date <= end_date`; dimensions, search types,
   aggregation modes, data states and filter operators are allowlisted; row
   limits and offsets match Google's documented bounds; page and property URLs
   are validated; unknown fields fail closed.
3. **Correct Search Analytics requests.** Requests use `type`, never deprecated
   `searchType`, and never send unsupported `orderBy`. Pagination uses the
   applied row limit. Response order is described rather than fabricated.
4. **Evidence envelope.** Analytics responses include the requested period,
   `America/Los_Angeles` source timezone, data state, response aggregation,
   pagination, source row-limit caveat, `first_incomplete_date` when supplied by
   Google, and a machine-readable completeness status. Recent/incomplete data
   must never be labelled complete.
5. **Unambiguous comparisons.** Period comparisons name `current` and
   `previous`; changes are always `current - previous`. Percentage changes from
   zero use `null` plus an explicit reason, not infinity.
6. **Bounded URL inspection.** Batch inspection accepts at most 100 unique URLs,
   uses bounded concurrency and per-item timeouts, preserves input order, and
   returns successes, failures and timeouts together with a partial/complete
   status. A single failure must not discard other results.
7. **Read-only sitemap surface.** Only sitemap list and detail operations are
   exposed. Their outputs retain errors, warnings, submitted/indexed counts,
   pending state and timestamps without mutating provider state.
8. **PetDog SEO-SXO workflows.** The server exposes composable tools for weekly
   query/page dynamics, queries for one page, pages losing clicks or CTR,
   opportunities in positions 4-10 and 11-20, query cannibalisation, top-100 URL
   inspection, canonical discrepancies, sitemap health and a normalized
   read-only SEO-SXO evidence package.
9. **Modular ownership.** Authentication, Google client access, strict models,
   Search Analytics, URL Inspection, sitemap reads, workflows and MCP
   registration live in separate modules. `gsc_server.py` remains a small
   compatibility entry point for existing launch commands.
10. **Operational readiness.** Stdio emits no non-protocol bytes on stdout;
    tool discovery succeeds without credentials; secrets and tokens stay outside
    the repository; README documents the read-only scope, tool contract,
    pagination/completeness limitations and rollback/deployment procedure.

## Required evidence

- A measured RED on the unfixed base for the read-only scope/tool surface and
  invalid `orderBy` request.
- One focused GREEN run covering the changed contracts, one repository test
  suite run, lint/compile/package checks, and a bounded stdio tool-discovery probe.
- Mandatory exact-candidate read-only Devin review and successful native GitHub
  checks on the published head.
- After merge, a runtime built from the exact merge commit and a live read-only
  canary that lists the PetDog property, runs a small finalized Search Analytics
  query, inspects one known public URL, and lists sitemaps. No provider mutation
  is permitted during acceptance.

## Out of scope

- Modifying `petdog.ru`, Search Console properties, users, sitemaps or indexing.
- Combining GSC with other providers inside this repository.
- Storing raw provider exports, OAuth secrets or customer/personal data.
- Scheduled ingestion, database persistence, dashboards or production writes.
- Ozon MCP work, which remains a separate workstream.
