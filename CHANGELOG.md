# Changelog

## 2026-04-13

- Bump all Python dependencies to their latest minor/patch versions via `uv lock --upgrade` (thanks @Herriaan, #24)
  - google-api-python-client 2.163.0 -> 2.194.0
  - google-auth 2.38.0 -> 2.49.2
  - google-auth-httplib2 0.2.0 -> 0.3.1
  - google-auth-oauthlib 1.2.1 -> 1.3.1
  - mcp 1.3.0 -> 1.27.2
  - pydantic 2.10.6 -> 2.13.4
  - plus various transitive dependencies
# 0.4.0 — PetDog read-only SEO-SXO fork

- Fixed the OAuth boundary to `webmasters.readonly` and removed every provider-write and interactive-auth MCP tool.
- Split the monolithic server into strict models, authentication, client, analytics, inspection, sitemap, workflow and server modules.
- Corrected Search Analytics request fields, pagination evidence and `current − previous` comparisons.
- Added bounded partial-tolerant inspection of up to 100 URLs.
- Added 18 annotated read-only tools and PetDog workflows for weekly dynamics, page queries, losses, CTR drops, opportunities, cannibalization, canonical checks and sitemap health.
- Added reproducible packaging, pinned CI and a read-only deployment/canary procedure.
