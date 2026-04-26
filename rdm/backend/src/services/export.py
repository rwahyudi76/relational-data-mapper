"""Export Results — export job results as CSV, Excel, or JSON.

Provides:
    - Export imported rows, failed rows, and stats
    - CSV export (lightweight, streaming-friendly)
    - Excel export (via openpyxl)
    - JSON export (structured)
    - Error export included

Usage:
    exporter = ResultExporter(session, job_id)
    csv_bytes = await exporter.export_csv()
    xlsx_bytes = await exporter.export_excel()
    json_data = await exporter.export_json()
"""

from __future__ import annotations

import csv
import io
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import select

from src.models.job import Job, JobError, JobRow

if TYPE_CHECKING:
    import uuid

    from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)


class ResultExporter:
    """Export job execution results in various formats."""

    def __init__(self, session: AsyncSession, job_id: uuid.UUID) -> None:
        self._session = session
        self._job_id = job_id
        self._job: Job | None = None

    async def _ensure_job(self) -> Job:
        """Load the job if not already loaded."""
        if self._job is None:
            result = await self._session.execute(
                select(Job).where(Job.id == self._job_id)
            )
            self._job = result.scalar_one_or_none()
            if not self._job:
                raise ValueError(f"Job {self._job_id} not found")
        return self._job

    # ── CSV Export ────────────────────────────────────────────────────

    async def export_csv(self, *, include_errors: bool = True) -> bytes:
        """Export job results as CSV.

        Returns UTF-8 encoded CSV bytes with BOM for Excel compatibility.
        """
        job = await self._ensure_job()
        output = io.StringIO()
        writer = csv.writer(output)

        # Header section: stats
        writer.writerow(["# Job Export"])
        writer.writerow(["Job ID", str(job.id)])
        writer.writerow(["Status", job.status.value])
        writer.writerow(["Total Rows", job.total_rows])
        writer.writerow(["Processed Rows", job.processed_rows])
        writer.writerow(["Failed Rows", job.failed_rows])
        writer.writerow(["Skipped Rows", job.skipped_rows])
        if job.result_summary:
            writer.writerow([
                "Elapsed (sec)",
                job.result_summary.get("elapsed_seconds", ""),
            ])
            writer.writerow([
                "Rows/sec",
                job.result_summary.get("rows_per_second", ""),
            ])
        writer.writerow([])

        # Imported rows
        rows = await self._get_job_rows()
        if rows:
            writer.writerow(["# Imported Rows"])
            # Determine columns from first row's data
            sample = rows[0]
            data_cols = list((sample.transformed_data or sample.source_data or {}).keys())
            writer.writerow(["row_id", "source_row_id", "status"] + data_cols)

            for row in rows:
                data = row.transformed_data or row.source_data or {}
                writer.writerow(
                    [str(row.id), row.source_row_id or "", row.status]
                    + [data.get(c, "") for c in data_cols]
                )
            writer.writerow([])

        # Errors section
        if include_errors:
            errors = await self._get_job_errors()
            if errors:
                writer.writerow(["# Errors"])
                writer.writerow([
                    "row_number", "error_type", "severity",
                    "message", "column_name", "source_value",
                ])
                for e in errors:
                    writer.writerow([
                        e.row_number or "",
                        e.error_code,
                        e.severity.value,
                        e.error_message,
                        e.column_name or "",
                        e.source_value or "",
                    ])

        # BOM + content for Excel UTF-8 compatibility
        csv_content = output.getvalue()
        output.close()
        return ("\ufeff" + csv_content).encode("utf-8")

    # ── Excel Export ──────────────────────────────────────────────────

    async def export_excel(self, *, include_errors: bool = True) -> bytes:
        """Export job results as Excel (.xlsx).

        Requires openpyxl. Returns raw xlsx bytes.
        """
        try:
            from openpyxl import Workbook
            from openpyxl.styles import Font
        except ImportError as err:
            raise RuntimeError(
                "openpyxl is required for Excel export. "
                "Install with: pip install openpyxl"
            ) from err

        job = await self._ensure_job()
        wb = Workbook()

        # ── Summary Sheet ────────────────────────────────────────────
        ws_summary = wb.active
        ws_summary.title = "Summary"
        header_font = Font(bold=True)

        summary_data = [
            ("Job ID", str(job.id)),
            ("Status", job.status.value),
            ("Job Type", job.job_type.value),
            ("Total Rows", job.total_rows),
            ("Processed Rows", job.processed_rows),
            ("Failed Rows", job.failed_rows),
            ("Skipped Rows", job.skipped_rows),
            ("Progress", f"{job.progress_percent}%"),
        ]
        if job.result_summary:
            summary_data.extend([
                ("Elapsed (sec)", job.result_summary.get("elapsed_seconds", "")),
                ("Rows/sec", job.result_summary.get("rows_per_second", "")),
            ])
        if job.started_at:
            summary_data.append(("Started At", job.started_at.isoformat()))
        if job.completed_at:
            summary_data.append(("Completed At", job.completed_at.isoformat()))

        for row_idx, (label, value) in enumerate(summary_data, start=1):
            ws_summary.cell(row=row_idx, column=1, value=label).font = header_font
            ws_summary.cell(row=row_idx, column=2, value=str(value))

        # ── Rows Sheet ───────────────────────────────────────────────
        rows = await self._get_job_rows()
        if rows:
            ws_rows = wb.create_sheet("Imported Rows")
            sample = rows[0]
            data_cols = list((sample.transformed_data or sample.source_data or {}).keys())
            headers = ["row_id", "source_row_id", "status"] + data_cols

            for col_idx, header in enumerate(headers, start=1):
                cell = ws_rows.cell(row=1, column=col_idx, value=header)
                cell.font = header_font

            for row_idx, row in enumerate(rows, start=2):
                data = row.transformed_data or row.source_data or {}
                ws_rows.cell(row=row_idx, column=1, value=str(row.id))
                ws_rows.cell(row=row_idx, column=2, value=row.source_row_id or "")
                ws_rows.cell(row=row_idx, column=3, value=row.status)
                for col_offset, col_name in enumerate(data_cols, start=4):
                    val = data.get(col_name, "")
                    ws_rows.cell(row=row_idx, column=col_offset, value=str(val))

        # ── Errors Sheet ─────────────────────────────────────────────
        if include_errors:
            errors = await self._get_job_errors()
            if errors:
                ws_errors = wb.create_sheet("Errors")
                error_headers = [
                    "row_number", "error_type", "severity",
                    "message", "column_name", "source_value",
                ]
                for col_idx, header in enumerate(error_headers, start=1):
                    cell = ws_errors.cell(row=1, column=col_idx, value=header)
                    cell.font = header_font

                for row_idx, e in enumerate(errors, start=2):
                    ws_errors.cell(row=row_idx, column=1, value=e.row_number or 0)
                    ws_errors.cell(row=row_idx, column=2, value=e.error_code)
                    ws_errors.cell(row=row_idx, column=3, value=e.severity.value)
                    ws_errors.cell(row=row_idx, column=4, value=e.error_message)
                    ws_errors.cell(row=row_idx, column=5, value=e.column_name or "")
                    ws_errors.cell(row=row_idx, column=6, value=e.source_value or "")

        # Write to bytes
        buffer = io.BytesIO()
        wb.save(buffer)
        xlsx_bytes = buffer.getvalue()
        buffer.close()

        logger.info(
            "export_excel_complete",
            job_id=str(self._job_id),
            size_bytes=len(xlsx_bytes),
        )
        return xlsx_bytes

    # ── JSON Export ───────────────────────────────────────────────────

    async def export_json(self, *, include_errors: bool = True) -> dict[str, Any]:
        """Export job results as a structured JSON dict."""
        job = await self._ensure_job()

        result: dict[str, Any] = {
            "job": {
                "id": str(job.id),
                "status": job.status.value,
                "job_type": job.job_type.value,
                "total_rows": job.total_rows,
                "processed_rows": job.processed_rows,
                "failed_rows": job.failed_rows,
                "skipped_rows": job.skipped_rows,
                "progress_percent": job.progress_percent,
                "result_summary": job.result_summary,
                "started_at": job.started_at.isoformat() if job.started_at else None,
                "completed_at": job.completed_at.isoformat() if job.completed_at else None,
            },
            "rows": [],
            "stats": job.result_summary or {},
        }

        rows = await self._get_job_rows()
        result["rows"] = [
            {
                "id": str(r.id),
                "source_row_id": r.source_row_id,
                "status": r.status,
                "source_data": r.source_data,
                "transformed_data": r.transformed_data,
            }
            for r in rows
        ]

        if include_errors:
            errors = await self._get_job_errors()
            result["errors"] = [
                {
                    "row_number": e.row_number,
                    "error_type": e.error_code,
                    "severity": e.severity.value,
                    "message": e.error_message,
                    "column_name": e.column_name,
                    "source_value": e.source_value,
                }
                for e in errors
            ]

        logger.info(
            "export_json_complete",
            job_id=str(self._job_id),
            row_count=len(result["rows"]),
        )
        return result

    # ── Data Loading ─────────────────────────────────────────────────

    async def _get_job_rows(self, limit: int = 100_000) -> list[JobRow]:
        """Fetch job rows."""
        result = await self._session.execute(
            select(JobRow)
            .where(JobRow.job_id == self._job_id)
            .order_by(JobRow.created_at.asc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def _get_job_errors(self, limit: int = 100_000) -> list[JobError]:
        """Fetch job errors."""
        result = await self._session.execute(
            select(JobError)
            .where(JobError.job_id == self._job_id)
            .order_by(JobError.row_number.asc())
            .limit(limit)
        )
        return list(result.scalars().all())
