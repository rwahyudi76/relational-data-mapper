"""Large sheet streaming service.

Streams Google Sheets with 100k+ rows in configurable chunks
using a memory-efficient async generator. Provides progress tracking.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import structlog

from src.services.google_rate_limiter import google_rate_limiter
from src.services.sheets import google_sheets_service

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

logger = structlog.get_logger(__name__)

DEFAULT_BATCH_SIZE = 1000
MAX_COLUMNS = 702  # ZZ in A1 notation


@dataclass
class StreamProgress:
    """Tracks progress of a streaming operation."""

    stream_id: str = field(default_factory=lambda: str(uuid4()))
    total_rows: int = 0
    fetched_rows: int = 0
    total_batches: int = 0
    completed_batches: int = 0
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    status: str = "pending"  # pending, streaming, completed, failed, cancelled
    error: str | None = None

    @property
    def progress_pct(self) -> float:
        if self.total_rows == 0:
            return 0.0
        return round((self.fetched_rows / self.total_rows) * 100, 2)

    @property
    def elapsed_seconds(self) -> float:
        return (datetime.now(UTC) - self.started_at).total_seconds()

    def to_dict(self) -> dict[str, Any]:
        return {
            "stream_id": self.stream_id,
            "total_rows": self.total_rows,
            "fetched_rows": self.fetched_rows,
            "total_batches": self.total_batches,
            "completed_batches": self.completed_batches,
            "progress_pct": self.progress_pct,
            "elapsed_seconds": round(self.elapsed_seconds, 2),
            "status": self.status,
            "error": self.error,
        }


def _col_letter(n: int) -> str:
    """Convert 0-based column index to A1 notation letter(s)."""
    result = ""
    n += 1  # 1-based
    while n > 0:
        n, remainder = divmod(n - 1, 26)
        result = chr(65 + remainder) + result
    return result


class SheetsStreamer:
    """Stream large Google Sheets in batches."""

    def __init__(self, batch_size: int = DEFAULT_BATCH_SIZE) -> None:
        self._batch_size = batch_size
        self._active_streams: dict[str, StreamProgress] = {}

    async def stream_sheet(
        self,
        access_token: str,
        spreadsheet_id: str,
        sheet_name: str,
        total_rows: int,
        total_cols: int,
        batch_size: int | None = None,
    ) -> AsyncGenerator[dict[str, Any], None]:
        """Stream a sheet's data in batches.

        Args:
            access_token: Valid Google access token.
            spreadsheet_id: Google Sheets spreadsheet ID.
            sheet_name: Name of the tab to stream.
            total_rows: Known total row count (from sheet properties).
            total_cols: Known total column count.
            batch_size: Override default batch size.

        Yields:
            Dict per batch with 'batch_index', 'rows', 'progress'.
        """
        chunk = batch_size or self._batch_size
        # +1 for header row
        total_data_rows = max(0, total_rows - 1)
        total_batches = math.ceil(total_data_rows / chunk) if total_data_rows > 0 else 0
        last_col = _col_letter(min(total_cols, MAX_COLUMNS) - 1)

        progress = StreamProgress(
            total_rows=total_data_rows,
            total_batches=total_batches,
            status="streaming",
        )
        self._active_streams[progress.stream_id] = progress

        logger.info(
            "sheet_stream_started",
            stream_id=progress.stream_id,
            spreadsheet_id=spreadsheet_id,
            sheet=sheet_name,
            total_rows=total_data_rows,
            batches=total_batches,
            batch_size=chunk,
        )

        try:
            # First fetch headers (row 1)
            headers_range = f"'{sheet_name}'!A1:{last_col}1"
            headers_data = await google_sheets_service.fetch_range(
                access_token, spreadsheet_id, headers_range
            )
            headers = headers_data[0] if headers_data else []

            for batch_idx in range(total_batches):
                start_row = 2 + (batch_idx * chunk)  # Row 2 is first data row
                end_row = min(start_row + chunk - 1, total_rows)

                range_str = f"'{sheet_name}'!A{start_row}:{last_col}{end_row}"

                await google_rate_limiter.acquire()
                batch_data = await google_sheets_service.fetch_range(
                    access_token, spreadsheet_id, range_str
                )

                rows_fetched = len(batch_data)
                progress.fetched_rows += rows_fetched
                progress.completed_batches += 1

                yield {
                    "batch_index": batch_idx,
                    "headers": headers,
                    "rows": batch_data,
                    "rows_in_batch": rows_fetched,
                    "progress": progress.to_dict(),
                }

            progress.status = "completed"
            logger.info(
                "sheet_stream_completed",
                stream_id=progress.stream_id,
                total_fetched=progress.fetched_rows,
                elapsed=round(progress.elapsed_seconds, 2),
            )

        except Exception as exc:
            progress.status = "failed"
            progress.error = str(exc)
            logger.error(
                "sheet_stream_failed",
                stream_id=progress.stream_id,
                error=str(exc),
            )
            raise

        finally:
            # Keep in active_streams for status queries; clean up after a delay
            pass

    def get_progress(self, stream_id: str) -> StreamProgress | None:
        """Get the progress of an active or recently completed stream."""
        return self._active_streams.get(stream_id)

    def cancel_stream(self, stream_id: str) -> bool:
        """Mark a stream as cancelled."""
        progress = self._active_streams.get(stream_id)
        if progress and progress.status == "streaming":
            progress.status = "cancelled"
            return True
        return False

    def cleanup(self, stream_id: str) -> None:
        """Remove a completed/failed stream from tracking."""
        self._active_streams.pop(stream_id, None)


# Module-level singleton
sheets_streamer = SheetsStreamer()
