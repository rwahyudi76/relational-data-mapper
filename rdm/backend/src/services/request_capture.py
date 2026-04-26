"""Request capture service — capture failed requests for replay debugging.

Stores request details (method, path, headers, body) with PII masking
and 7-day automatic retention. Enables re-executing failed requests
during incident investigation.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import DateTime, Integer, String, Text, delete, func, select
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.db.base import Base, TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    import uuid

    from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)

# Retention period for captured requests
RETENTION_DAYS = 7

# PII patterns to mask
_PII_PATTERNS = [
    (re.compile(r'"(password|secret|token|api_key|access_token|refresh_token)"\s*:\s*"[^"]*"', re.I),
     lambda m: f'"{m.group(1)}": "[REDACTED]"'),
    (re.compile(r'"(email)"\s*:\s*"[^"]*"', re.I),
     lambda m: f'"{m.group(1)}": "[REDACTED_EMAIL]"'),
    (re.compile(r'"(ssn|social_security)"\s*:\s*"[^"]*"', re.I),
     lambda m: f'"{m.group(1)}": "[REDACTED_SSN]"'),
    (re.compile(r'"(credit_card|card_number)"\s*:\s*"[^"]*"', re.I),
     lambda m: f'"{m.group(1)}": "[REDACTED_CC]"'),
    (re.compile(r'(Authorization|Cookie)\s*:\s*.+', re.I),
     lambda m: f'{m.group(0).split(":")[0]}: [REDACTED]'),
]

# Headers to always strip
_SENSITIVE_HEADERS = {
    "authorization", "cookie", "set-cookie", "x-api-key",
    "x-auth-token", "proxy-authorization",
}


# ── Model ────────────────────────────────────────────────────────────────────


class CapturedRequest(UUIDMixin, TimestampMixin, Base):
    """A captured failed request for replay debugging."""

    __tablename__ = "captured_requests"

    method: Mapped[str] = mapped_column(String(10), nullable=False)
    path: Mapped[str] = mapped_column(String(2048), nullable=False, index=True)
    query_string: Mapped[str | None] = mapped_column(Text, nullable=True)
    headers: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_type: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # Response info
    status_code: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    response_body: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Context
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True, index=True
    )
    correlation_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)
    duration_ms: Mapped[float | None] = mapped_column(nullable=True)

    # Retention
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )

    def __repr__(self) -> str:
        return f"<CapturedRequest {self.method} {self.path} [{self.status_code}]>"


# ── PII masking ──────────────────────────────────────────────────────────────


def mask_pii(text: str | None) -> str | None:
    """Apply PII masking patterns to text."""
    if not text:
        return text
    result = text
    for pattern, replacement in _PII_PATTERNS:
        result = pattern.sub(replacement, result)
    return result


def sanitize_headers(headers: dict[str, str]) -> dict[str, str]:
    """Remove sensitive headers and mask values."""
    return {
        k: "[REDACTED]" if k.lower() in _SENSITIVE_HEADERS else v
        for k, v in headers.items()
    }


# ── Service functions ────────────────────────────────────────────────────────


async def capture_request(
    session: AsyncSession,
    *,
    method: str,
    path: str,
    status_code: int,
    query_string: str | None = None,
    headers: dict[str, str] | None = None,
    body: str | None = None,
    content_type: str | None = None,
    response_body: str | None = None,
    error_message: str | None = None,
    user_id: uuid.UUID | None = None,
    correlation_id: str | None = None,
    ip_address: str | None = None,
    duration_ms: float | None = None,
) -> CapturedRequest:
    """Capture a failed request with PII masking applied."""
    now = datetime.now(UTC)

    record = CapturedRequest(
        method=method,
        path=path,
        query_string=query_string,
        headers=sanitize_headers(headers) if headers else None,
        body=mask_pii(body),
        content_type=content_type,
        status_code=status_code,
        response_body=mask_pii(response_body)[:10_000] if response_body else None,
        error_message=error_message[:2000] if error_message else None,
        user_id=user_id,
        correlation_id=correlation_id,
        ip_address=ip_address,
        duration_ms=duration_ms,
        expires_at=now + timedelta(days=RETENTION_DAYS),
    )
    session.add(record)
    await session.flush()

    logger.info(
        "request_captured",
        capture_id=str(record.id),
        method=method,
        path=path,
        status_code=status_code,
    )
    return record


async def list_captured_requests(
    session: AsyncSession,
    *,
    status_code: int | None = None,
    method: str | None = None,
    path_contains: str | None = None,
    user_id: uuid.UUID | None = None,
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    """List captured requests, paginated and filtered."""
    now = datetime.now(UTC)
    query = select(CapturedRequest).where(CapturedRequest.expires_at > now)

    if status_code:
        query = query.where(CapturedRequest.status_code == status_code)
    if method:
        query = query.where(CapturedRequest.method == method.upper())
    if path_contains:
        query = query.where(CapturedRequest.path.contains(path_contains))
    if user_id:
        query = query.where(CapturedRequest.user_id == user_id)

    count_q = select(func.count()).select_from(query.subquery())
    total = (await session.execute(count_q)).scalar() or 0

    offset = (page - 1) * page_size
    query = query.order_by(CapturedRequest.created_at.desc()).offset(offset).limit(page_size)
    result = await session.execute(query)

    return {
        "items": [_serialize(r) for r in result.scalars().all()],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


async def get_captured_request(
    session: AsyncSession,
    capture_id: uuid.UUID,
) -> CapturedRequest | None:
    """Fetch a single captured request by ID."""
    result = await session.execute(
        select(CapturedRequest).where(CapturedRequest.id == capture_id)
    )
    return result.scalar_one_or_none()


async def cleanup_expired(session: AsyncSession) -> int:
    """Delete captured requests past their retention date. Returns count deleted."""
    now = datetime.now(UTC)
    result = await session.execute(
        delete(CapturedRequest).where(CapturedRequest.expires_at <= now)
    )
    count = result.rowcount or 0
    if count > 0:
        logger.info("captured_requests_cleaned", deleted=count)
    return count


# ── Serialization ────────────────────────────────────────────────────────────


def _serialize(record: CapturedRequest) -> dict[str, Any]:
    return {
        "id": str(record.id),
        "method": record.method,
        "path": record.path,
        "query_string": record.query_string,
        "headers": record.headers,
        "content_type": record.content_type,
        "status_code": record.status_code,
        "error_message": record.error_message,
        "user_id": str(record.user_id) if record.user_id else None,
        "correlation_id": record.correlation_id,
        "ip_address": record.ip_address,
        "duration_ms": record.duration_ms,
        "created_at": record.created_at.isoformat() if record.created_at else None,
        "expires_at": record.expires_at.isoformat() if record.expires_at else None,
    }
