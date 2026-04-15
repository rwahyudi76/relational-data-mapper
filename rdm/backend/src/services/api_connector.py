"""REST API source connector.

Connect to external REST APIs with configurable authentication,
pagination handling, and JSON path data extraction.
"""

from __future__ import annotations

import time
from enum import Enum
from typing import Any

import httpx
import structlog

from src.errors import ConnectionError, ExternalServiceError, ValidationError
from src.services.circuit_breaker import circuit_breaker_registry

logger = structlog.get_logger(__name__)

DEFAULT_TIMEOUT = 30.0
MAX_PAGES = 100  # Safety limit


class AuthMethod(str, Enum):
    NONE = "none"
    BEARER = "bearer"
    API_KEY_HEADER = "api_key_header"
    API_KEY_QUERY = "api_key_query"
    BASIC = "basic"


class PaginationType(str, Enum):
    NONE = "none"
    OFFSET = "offset"          # ?offset=0&limit=100
    CURSOR = "cursor"          # ?cursor=abc123
    PAGE_NUMBER = "page_number"  # ?page=1&per_page=100
    LINK_HEADER = "link_header"  # RFC 5988 Link header


class APISourceConfig:
    """Configuration for a REST API source."""

    def __init__(
        self,
        url: str,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        query_params: dict[str, str] | None = None,
        body: dict[str, Any] | None = None,
        auth_method: AuthMethod = AuthMethod.NONE,
        auth_credentials: dict[str, str] | None = None,
        pagination_type: PaginationType = PaginationType.NONE,
        pagination_config: dict[str, Any] | None = None,
        json_path: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self.url = url
        self.method = method.upper()
        self.headers = headers or {}
        self.query_params = query_params or {}
        self.body = body
        self.auth_method = auth_method
        self.auth_credentials = auth_credentials or {}
        self.pagination_type = pagination_type
        self.pagination_config = pagination_config or {}
        self.json_path = json_path
        self.timeout = timeout

        self._validate()

    def _validate(self) -> None:
        if not self.url.startswith(("http://", "https://")):
            raise ValidationError(
                message="API URL must start with http:// or https://",
                error_code="RDM-5060",
            )
        if self.method not in ("GET", "POST"):
            raise ValidationError(
                message="Only GET and POST methods are supported for API sources",
                error_code="RDM-5061",
            )


def _build_auth_headers(config: APISourceConfig) -> dict[str, str]:
    """Build authentication headers from config."""
    headers = dict(config.headers)

    if config.auth_method == AuthMethod.BEARER:
        token = config.auth_credentials.get("token", "")
        headers["Authorization"] = f"Bearer {token}"

    elif config.auth_method == AuthMethod.API_KEY_HEADER:
        key_name = config.auth_credentials.get("header_name", "X-API-Key")
        key_value = config.auth_credentials.get("api_key", "")
        headers[key_name] = key_value

    elif config.auth_method == AuthMethod.BASIC:
        import base64
        username = config.auth_credentials.get("username", "")
        password = config.auth_credentials.get("password", "")
        encoded = base64.b64encode(f"{username}:{password}".encode()).decode()
        headers["Authorization"] = f"Basic {encoded}"

    return headers


def _build_query_params(config: APISourceConfig) -> dict[str, str]:
    """Build query parameters including auth if needed."""
    params = dict(config.query_params)

    if config.auth_method == AuthMethod.API_KEY_QUERY:
        param_name = config.auth_credentials.get("param_name", "api_key")
        param_value = config.auth_credentials.get("api_key", "")
        params[param_name] = param_value

    return params


def _resolve_json_path(data: Any, path: str) -> Any:
    """Resolve a dot-notation path in a JSON response."""
    current = data
    for segment in path.split("."):
        if isinstance(current, dict) and segment in current:
            current = current[segment]
        elif isinstance(current, list) and segment.isdigit():
            idx = int(segment)
            if idx < len(current):
                current = current[idx]
            else:
                return []
        else:
            return []
    return current


class APISourceConnector:
    """Connects to REST APIs and extracts tabular data."""

    async def fetch(
        self,
        config: APISourceConfig,
        max_rows: int = 10000,
    ) -> dict[str, Any]:
        """Fetch data from a REST API with pagination support.

        Returns:
            Dict with 'headers', 'rows', 'total_rows', 'pages_fetched'.
        """
        breaker = circuit_breaker_registry.get_or_create(f"api:{config.url}")

        all_records: list[dict[str, Any]] = []
        pages_fetched = 0
        next_cursor: str | None = None
        next_url: str | None = config.url
        offset = 0

        while pages_fetched < MAX_PAGES and len(all_records) < max_rows:
            if next_url is None:
                break

            headers = _build_auth_headers(config)
            params = _build_query_params(config)

            # Add pagination params
            if config.pagination_type == PaginationType.OFFSET:
                page_size = config.pagination_config.get("page_size", 100)
                params[config.pagination_config.get("offset_param", "offset")] = str(offset)
                params[config.pagination_config.get("limit_param", "limit")] = str(page_size)

            elif config.pagination_type == PaginationType.CURSOR and next_cursor:
                params[config.pagination_config.get("cursor_param", "cursor")] = next_cursor

            elif config.pagination_type == PaginationType.PAGE_NUMBER:
                page_num = pages_fetched + 1
                params[config.pagination_config.get("page_param", "page")] = str(page_num)
                per_page = config.pagination_config.get("per_page", 100)
                params[config.pagination_config.get("per_page_param", "per_page")] = str(per_page)

            # Execute request through circuit breaker
            response = await breaker.call(self._make_request, next_url, config.method, headers, params, config.body, config.timeout)

            if response.status_code != 200:
                raise ExternalServiceError(
                    message=f"API returned {response.status_code}: {response.text[:500]}",
                    error_code="RDM-7030",
                )

            data = response.json()
            pages_fetched += 1

            # Extract records using json_path
            records = data
            if config.json_path:
                records = _resolve_json_path(data, config.json_path)

            if isinstance(records, list):
                all_records.extend(records)
            elif isinstance(records, dict):
                all_records.append(records)
            else:
                break

            # Handle pagination — determine next page
            if config.pagination_type == PaginationType.NONE:
                break

            elif config.pagination_type == PaginationType.OFFSET:
                page_size = config.pagination_config.get("page_size", 100)
                if len(records) < page_size:
                    break
                offset += page_size

            elif config.pagination_type == PaginationType.CURSOR:
                cursor_path = config.pagination_config.get("next_cursor_path", "next_cursor")
                next_cursor = _resolve_json_path(data, cursor_path) if isinstance(data, dict) else None
                if not next_cursor:
                    break

            elif config.pagination_type == PaginationType.PAGE_NUMBER:
                per_page = config.pagination_config.get("per_page", 100)
                if len(records) < per_page:
                    break

            elif config.pagination_type == PaginationType.LINK_HEADER:
                next_url = _parse_link_header(response.headers.get("Link", ""))
                if not next_url:
                    break

        # Flatten records to tabular format
        return self._records_to_table(all_records[:max_rows], pages_fetched)

    async def test_connection(self, config: APISourceConfig) -> dict[str, Any]:
        """Test an API connection.

        Returns:
            Dict with 'connected', 'latency_ms', 'status_code', 'sample_keys'.
        """
        headers = _build_auth_headers(config)
        params = _build_query_params(config)

        start = time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=config.timeout) as client:
                response = await client.request(
                    config.method, config.url, headers=headers, params=params,
                )
            latency_ms = round((time.monotonic() - start) * 1000, 2)

            data = response.json() if response.headers.get("content-type", "").startswith("application/json") else {}

            sample_keys = []
            if isinstance(data, dict):
                sample_keys = list(data.keys())[:10]
            elif isinstance(data, list) and data and isinstance(data[0], dict):
                sample_keys = list(data[0].keys())[:10]

            return {
                "connected": response.status_code < 400,
                "status_code": response.status_code,
                "latency_ms": latency_ms,
                "sample_keys": sample_keys,
            }

        except Exception as exc:
            latency_ms = round((time.monotonic() - start) * 1000, 2)
            return {
                "connected": False,
                "status_code": None,
                "latency_ms": latency_ms,
                "error": str(exc),
            }

    @staticmethod
    async def _make_request(
        url: str,
        method: str,
        headers: dict[str, str],
        params: dict[str, str],
        body: dict[str, Any] | None,
        timeout: float,
    ) -> httpx.Response:
        """Execute a single HTTP request."""
        async with httpx.AsyncClient(timeout=timeout) as client:
            if method == "GET":
                return await client.get(url, headers=headers, params=params)
            else:
                return await client.post(url, headers=headers, params=params, json=body)

    @staticmethod
    def _records_to_table(
        records: list[dict[str, Any]],
        pages_fetched: int,
    ) -> dict[str, Any]:
        """Convert list of dicts to tabular format."""
        if not records:
            return {"headers": [], "rows": [], "total_rows": 0, "pages_fetched": pages_fetched}

        # Collect all keys
        all_keys: list[str] = []
        seen: set[str] = set()
        for rec in records:
            if isinstance(rec, dict):
                for key in rec:
                    if key not in seen:
                        all_keys.append(key)
                        seen.add(key)

        rows = [
            [rec.get(key) if isinstance(rec, dict) else rec for key in all_keys]
            for rec in records
        ]

        return {
            "headers": all_keys,
            "rows": rows,
            "total_rows": len(rows),
            "pages_fetched": pages_fetched,
        }


def _parse_link_header(link_header: str) -> str | None:
    """Parse RFC 5988 Link header to find 'next' URL."""
    if not link_header:
        return None

    for part in link_header.split(","):
        part = part.strip()
        if 'rel="next"' in part or "rel='next'" in part:
            url_part = part.split(";")[0].strip()
            if url_part.startswith("<") and url_part.endswith(">"):
                return url_part[1:-1]

    return None


# Module-level singleton
api_source_connector = APISourceConnector()
