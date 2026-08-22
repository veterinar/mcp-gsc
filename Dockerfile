FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim
WORKDIR /app

# Copy dependency files first for layer caching — deps only reinstall when these change.
# uv.lock is included so installs are fully locked and reproducible.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --no-cache --frozen --no-install-project

# Copy application code: the gsc_mcp package plus the gsc_server.py shim.
COPY gsc_server.py ./
COPY gsc_mcp ./gsc_mcp
RUN uv sync --no-cache --frozen

# No credentials or tokens are copied into the image. Mount them at runtime if needed:
#   -e GSC_CREDENTIALS_PATH=/run/secrets/gsc_sa.json  (service account)
#   -e GSC_CONFIG_DIR=/run/secrets                    (cached OAuth token dir)

# Default to stdio transport; override with MCP_TRANSPORT=sse for remote/network use
CMD ["uv", "run", "--no-sync", "python", "gsc_server.py"]
