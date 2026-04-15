"""Google Sheets service.

List spreadsheets, browse tabs, fetch preview data with column detection.
"""

from __future__ import annotations

from typing import Any

import httpx
import structlog

from src.errors import ExternalServiceError, NotFoundError
from src.services.google_rate_limiter import google_rate_limiter

logger = structlog.get_logger(__name__)

SHEETS_API_BASE = "https://sheets.googleapis.com/v4/spreadsheets"
DRIVE_API_BASE = "https://www.googleapis.com/drive/v3"


class GoogleSheetsService:
    """Read-only operations on Google Sheets via REST API."""

    async def list_spreadsheets(
        self,
        access_token: str,
        page_size: int = 50,
        page_token: str | None = None,
    ) -> dict[str, Any]:
        """List spreadsheets accessible by the connected Google account.

        Returns:
            Dict with 'files' list and optional 'next_page_token'.
        """
        await google_rate_limiter.acquire()

        params: dict[str, Any] = {
            "q": "mimeType='application/vnd.google-apps.spreadsheet'",
            "pageSize": min(page_size, 100),
            "fields": "nextPageToken,files(id,name,modifiedTime,owners,thumbnailLink)",
            "orderBy": "modifiedTime desc",
        }
        if page_token:
            params["pageToken"] = page_token

        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.get(
                f"{DRIVE_API_BASE}/files",
                headers={"Authorization": f"Bearer {access_token}"},
                params=params,
            )

        if response.status_code != 200:
            _handle_google_error(response, "list spreadsheets")

        data = response.json()

        return {
            "files": [
                {
                    "id": f["id"],
                    "name": f["name"],
                    "modified_at": f.get("modifiedTime"),
                    "owner": (f.get("owners") or [{}])[0].get("displayName"),
                    "thumbnail_url": f.get("thumbnailLink"),
                }
                for f in data.get("files", [])
            ],
            "next_page_token": data.get("nextPageToken"),
        }

    async def list_tabs(
        self,
        access_token: str,
        spreadsheet_id: str,
    ) -> list[dict[str, Any]]:
        """List all sheets (tabs) within a spreadsheet.

        Returns:
            List of dicts with sheet_id, title, index, row_count, col_count.
        """
        await google_rate_limiter.acquire()

        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.get(
                f"{SHEETS_API_BASE}/{spreadsheet_id}",
                headers={"Authorization": f"Bearer {access_token}"},
                params={"fields": "sheets.properties"},
            )

        if response.status_code == 404:
            raise NotFoundError(
                message=f"Spreadsheet {spreadsheet_id} not found or not accessible",
                error_code="RDM-2020",
            )
        if response.status_code != 200:
            _handle_google_error(response, "list tabs")

        data = response.json()
        sheets = data.get("sheets", [])

        return [
            {
                "sheet_id": s["properties"]["sheetId"],
                "title": s["properties"]["title"],
                "index": s["properties"]["index"],
                "row_count": s["properties"].get("gridProperties", {}).get("rowCount", 0),
                "col_count": s["properties"].get("gridProperties", {}).get("columnCount", 0),
            }
            for s in sheets
        ]

    async def fetch_preview(
        self,
        access_token: str,
        spreadsheet_id: str,
        sheet_name: str | None = None,
        max_rows: int = 100,
    ) -> dict[str, Any]:
        """Fetch first N rows of a sheet for preview.

        Returns:
            Dict with 'headers', 'rows', 'total_rows', 'total_cols'.
        """
        await google_rate_limiter.acquire()

        # Default to first sheet
        range_str = f"'{sheet_name}'!A1:ZZ{max_rows + 1}" if sheet_name else f"A1:ZZ{max_rows + 1}"

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                f"{SHEETS_API_BASE}/{spreadsheet_id}/values/{range_str}",
                headers={"Authorization": f"Bearer {access_token}"},
                params={"valueRenderOption": "UNFORMATTED_VALUE", "dateTimeRenderOption": "FORMATTED_STRING"},
            )

        if response.status_code == 404:
            raise NotFoundError(
                message=f"Sheet '{sheet_name}' not found in spreadsheet {spreadsheet_id}",
                error_code="RDM-2021",
            )
        if response.status_code != 200:
            _handle_google_error(response, "fetch preview")

        data = response.json()
        values = data.get("values", [])

        if not values:
            return {"headers": [], "rows": [], "total_rows": 0, "total_cols": 0}

        headers = [str(h) for h in values[0]]
        rows = values[1:]

        # Normalize row lengths to match headers
        normalized_rows = []
        for row in rows:
            if len(row) < len(headers):
                row = row + [None] * (len(headers) - len(row))
            elif len(row) > len(headers):
                row = row[: len(headers)]
            normalized_rows.append(row)

        return {
            "headers": headers,
            "rows": normalized_rows,
            "total_rows": len(normalized_rows),
            "total_cols": len(headers),
        }

    async def fetch_range(
        self,
        access_token: str,
        spreadsheet_id: str,
        range_str: str,
    ) -> list[list[Any]]:
        """Fetch a specific range of cells.

        Returns:
            2D list of cell values.
        """
        await google_rate_limiter.acquire()

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                f"{SHEETS_API_BASE}/{spreadsheet_id}/values/{range_str}",
                headers={"Authorization": f"Bearer {access_token}"},
                params={"valueRenderOption": "UNFORMATTED_VALUE"},
            )

        if response.status_code != 200:
            _handle_google_error(response, "fetch range")

        return response.json().get("values", [])


def _handle_google_error(response: httpx.Response, operation: str) -> None:
    """Raise a structured error from a failed Google API response."""
    try:
        detail = response.json().get("error", {}).get("message", response.text)
    except Exception:
        detail = response.text

    logger.error(
        "google_api_error",
        operation=operation,
        status=response.status_code,
        detail=detail,
    )
    raise ExternalServiceError(
        message=f"Google Sheets API error ({operation}): {detail}",
        error_code="RDM-7020",
    )


# Module-level singleton
google_sheets_service = GoogleSheetsService()
