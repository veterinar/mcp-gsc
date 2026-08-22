"""Compatibility entrypoint for the read-only GSC MCP server.

The historical single-file implementation was removed; all logic now lives
in the ``gsc_mcp`` package. This module preserves existing launch commands
(``python gsc_server.py`` and the console scripts) and re-exports the names
legacy callers imported.
"""

from __future__ import annotations

from gsc_mcp import READONLY_SCOPE as SCOPES_LIST  # noqa: F401
from gsc_mcp import __version__  # noqa: F401
from gsc_mcp.auth import get_gsc_service  # noqa: F401
from gsc_mcp.server import main, mcp  # noqa: F401

SCOPES = [SCOPES_LIST]

if __name__ == "__main__":
    main()
