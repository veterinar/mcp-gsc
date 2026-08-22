"""Read-only Google Search Console MCP package (PetDog SEO-SXO fork).

Modules:
- models: strict Pydantic input contracts (read-only surface).
- auth: credential loading (service account or cached OAuth token); never
  opens a browser and never requests write scope.
- client: bounded read-only Google Search Console API accessor.
- analytics: Search Analytics execution, normalization, comparisons.
- inspection: single and bounded batch URL inspection.
- sitemaps: read-only sitemap list/detail.
- workflows: deterministic SEO-SXO workflows.
- server: FastMCP registration and the stdio/SSE entrypoint.

This package exposes no write, delete or interactive-auth surface.
"""

__version__ = "0.4.0"

READONLY_SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"

__all__ = ["READONLY_SCOPE", "__version__"]
