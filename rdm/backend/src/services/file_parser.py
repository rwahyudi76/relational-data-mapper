"""CSV and Excel file parser.

Parses uploaded CSV/XLSX files with encoding detection, validates size,
and feeds data through the type detection pipeline.
"""

from __future__ import annotations

import csv
import io
from typing import Any

import chardet
import structlog
from openpyxl import load_workbook

from src.config import get_settings
from src.errors import ValidationError
from src.services.type_detector import column_type_result_to_dict, detect_all_columns

logger = structlog.get_logger(__name__)

# Supported MIME types
SUPPORTED_CSV_TYPES = {
    "text/csv",
    "text/plain",
    "application/csv",
    "application/vnd.ms-excel",
}
SUPPORTED_XLSX_TYPES = {
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def _detect_encoding(raw_bytes: bytes) -> str:
    """Detect file encoding using chardet."""
    result = chardet.detect(raw_bytes[:10_000])  # Sample first 10KB
    encoding = result.get("encoding", "utf-8") or "utf-8"
    confidence = result.get("confidence", 0)
    logger.debug("encoding_detected", encoding=encoding, confidence=confidence)
    return encoding


def parse_csv(
    content: bytes,
    max_preview_rows: int = 500,
) -> dict[str, Any]:
    """Parse CSV file content.

    Args:
        content: Raw file bytes.
        max_preview_rows: Maximum rows to return for preview.

    Returns:
        Dict with headers, rows, row_count, column_types.
    """
    encoding = _detect_encoding(content)

    try:
        text = content.decode(encoding)
    except (UnicodeDecodeError, LookupError):
        # Fallback to utf-8 with error replacement
        text = content.decode("utf-8", errors="replace")

    # Detect dialect
    sample = text[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample)
    except csv.Error:
        dialect = csv.excel  # type: ignore[assignment]

    reader = csv.reader(io.StringIO(text), dialect)

    rows_list: list[list[str]] = []
    for row in reader:
        rows_list.append(row)

    if not rows_list:
        raise ValidationError(
            message="CSV file is empty",
            error_code="RDM-5020",
        )

    headers = rows_list[0]
    data_rows = rows_list[1:]
    total_rows = len(data_rows)

    # Limit for preview
    preview_rows = data_rows[:max_preview_rows]

    # Run type detection
    type_results = detect_all_columns(headers, preview_rows)

    return {
        "headers": headers,
        "rows": preview_rows,
        "total_rows": total_rows,
        "column_count": len(headers),
        "encoding": encoding,
        "column_types": [column_type_result_to_dict(r) for r in type_results],
    }


def parse_xlsx(
    content: bytes,
    sheet_name: str | None = None,
    max_preview_rows: int = 500,
) -> dict[str, Any]:
    """Parse XLSX file content.

    Args:
        content: Raw file bytes.
        sheet_name: Optional sheet name; defaults to active sheet.
        max_preview_rows: Maximum rows to return for preview.

    Returns:
        Dict with headers, rows, row_count, sheet_names, active_sheet, column_types.
    """
    try:
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:
        raise ValidationError(
            message=f"Invalid XLSX file: {exc}",
            error_code="RDM-5021",
        ) from exc

    sheet_names = wb.sheetnames

    if sheet_name:
        if sheet_name not in sheet_names:
            wb.close()
            raise ValidationError(
                message=f"Sheet '{sheet_name}' not found. Available: {sheet_names}",
                error_code="RDM-5022",
            )
        ws = wb[sheet_name]
    else:
        ws = wb.active
        sheet_name = ws.title  # type: ignore[union-attr]

    # Read rows
    all_rows: list[list[Any]] = []
    for row in ws.iter_rows(values_only=True):  # type: ignore[union-attr]
        all_rows.append(list(row))

    wb.close()

    if not all_rows:
        raise ValidationError(
            message="XLSX sheet is empty",
            error_code="RDM-5023",
        )

    headers = [str(h) if h is not None else f"Column_{i}" for i, h in enumerate(all_rows[0])]
    data_rows = all_rows[1:]
    total_rows = len(data_rows)

    preview_rows = data_rows[:max_preview_rows]

    # Run type detection
    type_results = detect_all_columns(headers, preview_rows)

    return {
        "headers": headers,
        "rows": preview_rows,
        "total_rows": total_rows,
        "column_count": len(headers),
        "sheet_names": sheet_names,
        "active_sheet": sheet_name,
        "column_types": [column_type_result_to_dict(r) for r in type_results],
    }


def validate_upload_size(content_length: int) -> None:
    """Validate that the upload does not exceed the max allowed size."""
    settings = get_settings()
    max_bytes = settings.max_upload_size_bytes
    if content_length > max_bytes:
        raise ValidationError(
            message=f"File size ({content_length} bytes) exceeds maximum ({max_bytes} bytes / {settings.MAX_UPLOAD_SIZE_MB}MB)",
            error_code="RDM-5024",
        )
