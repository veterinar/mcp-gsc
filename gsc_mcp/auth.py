"""Read-only credential loading for Google Search Console.

Loads an existing OAuth token (refreshing it if expired) or a service account
key. It NEVER opens a browser, never runs an interactive flow, never deletes
tokens, and only ever requests `webmasters.readonly`.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Optional

import httplib2
from google.auth.transport.requests import Request
from google.oauth2 import credentials as oauth_credentials
from google.oauth2 import service_account
from google_auth_httplib2 import AuthorizedHttp
from googleapiclient.discovery import build
from platformdirs import user_config_dir

from . import READONLY_SCOPE

logger = logging.getLogger("gsc_mcp.auth")

DEFAULT_TIMEOUT_SECONDS = 30

GENERIC_TOKEN_LOAD_FAILURE = "credential load failed; skipping this source"


def _default_token_path() -> str:
    base = os.environ.get("GSC_CONFIG_DIR") or user_config_dir("mcp-gsc")
    return os.path.join(base, "token.json")


def _skip_oauth() -> bool:
    return os.environ.get("GSC_SKIP_OAUTH", "").strip().lower() in {"1", "true", "yes"}


def _declared_scopes(data: dict) -> list[str]:
    """Scopes declared in a cached token file (string or list)."""
    raw = data.get("scopes", data.get("scope"))
    if isinstance(raw, str):
        return [s for s in raw.split() if s]
    if isinstance(raw, list):
        return [str(s) for s in raw]
    return []


def _getenv_path(name: str, default: str | None = None) -> Optional[Path]:
    value = os.environ.get(name) or default
    if not value:
        return None
    path = Path(value).expanduser()
    if not path.is_file():
        return None
    return path


def _load_cached_oauth_token() -> Optional[oauth_credentials.Credentials]:
    """Load token.json if present; refresh in place when expired.

    If the token cannot be refreshed (no refresh token / offline failure),
    return None. No browser flow is ever started and no token is deleted.
    """
    token_path = _getenv_path("GSC_TOKEN_FILE", _default_token_path())
    if token_path is None:
        return None
    try:
        data = json.loads(token_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        logger.warning(GENERIC_TOKEN_LOAD_FAILURE)
        return None

    if set(_declared_scopes(data)) != {READONLY_SCOPE}:
        logger.warning(GENERIC_TOKEN_LOAD_FAILURE)
        return None

    refresh_token = data.get("refresh_token")
    if not refresh_token:
        logger.warning("cached token has no refresh_token; ignoring it")
        return None

    creds = oauth_credentials.Credentials(
        token=data.get("token") or data.get("access_token"),
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=data.get("client_id") or data.get("client_id_web"),
        client_secret=data.get("client_secret") or data.get("client_secret_web"),
        scopes=[READONLY_SCOPE],
    )
    if not creds.valid:
        try:
            creds.refresh(Request())
            logger.info("refreshed cached OAuth token (scope: webmasters.readonly)")
        except Exception:  # noqa: BLE001 - fall back to service account
            logger.warning(GENERIC_TOKEN_LOAD_FAILURE)
            return None
    return creds


def _load_service_account() -> Optional[service_account.Credentials]:
    key_path = (
        _getenv_path("GSC_CREDENTIALS_PATH")
        or _getenv_path("GOOGLE_APPLICATION_CREDENTIALS")
    )
    if key_path is None:
        return None
    try:
        creds = service_account.Credentials.from_service_account_file(
            str(key_path), scopes=[READONLY_SCOPE]
        )
        if not creds.valid:
            creds.refresh(Request())
        logger.info("loaded service account credentials (scope: webmasters.readonly)")
        return creds
    except Exception:  # noqa: BLE001
        logger.warning(GENERIC_TOKEN_LOAD_FAILURE)
        return None


def get_readonly_credentials() -> oauth_credentials.Credentials | service_account.Credentials:
    """Return usable credentials for the read-only scope.

    Order: cached OAuth token (may be refreshed) -> service account.
    Raises RuntimeError when neither is available; this module never
    initiates an interactive browser flow and never requests write scope.
    """
    if _skip_oauth():
        creds = _load_service_account()
    else:
        creds = _load_cached_oauth_token() or _load_service_account()
    if creds is None:
        raise RuntimeError(
            "No usable credentials: provide a cached token.json (with a "
            "refresh_token) or set GSC_CREDENTIALS_PATH to a service account "
            "key file. This read-only build cannot start a browser flow."
        )
    if set(creds.scopes or []) != {READONLY_SCOPE}:
        raise RuntimeError(
            f"Refusing credentials with scopes other than {READONLY_SCOPE}"
        )
    return creds


def get_gsc_service():
    """Build the searchconsole v1 service with read-only credentials.

    Timeout is bounded at the httplib2 transport layer. No credentials
    or token contents are ever logged.
    """
    creds = get_readonly_credentials()
    http = AuthorizedHttp(creds, http=httplib2.Http(timeout=DEFAULT_TIMEOUT_SECONDS))
    return build("searchconsole", "v1", http=http, cache_discovery=False)
