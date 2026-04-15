"""Pagination helpers — supports both offset and cursor-based pagination.

Usage in routes:
    from src.utils.pagination import OffsetParams, CursorParams, paginate_offset, paginate_cursor

    @router.get("/items")
    async def list_items(
        pagination: OffsetParams = Depends(),
        session: AsyncSession = Depends(get_session),
    ):
        query = select(Item).where(Item.is_deleted == False)
        return await paginate_offset(session, query, pagination)
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from typing import Any, Generic, Sequence, TypeVar

from pydantic import BaseModel, Field
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

T = TypeVar("T")


# ── Offset-based Pagination ──────────────────────────────────────────────


class OffsetParams(BaseModel):
    """Query parameters for offset-based pagination."""

    page: int = Field(default=1, ge=1, description="Page number (1-indexed)")
    page_size: int = Field(default=20, ge=1, le=100, description="Items per page")

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


class OffsetPage(BaseModel, Generic[T]):
    """Response wrapper for offset-paginated results."""

    items: list[Any]
    total: int
    page: int
    page_size: int
    total_pages: int
    has_next: bool
    has_prev: bool


async def paginate_offset(
    session: AsyncSession,
    query: Select,  # type: ignore[type-arg]
    params: OffsetParams,
) -> OffsetPage:  # type: ignore[type-arg]
    """Execute a query with offset pagination and return a page."""
    # Get total count
    count_query = select(func.count()).select_from(query.subquery())
    total_result = await session.execute(count_query)
    total = total_result.scalar() or 0

    # Get page items
    paginated_query = query.offset(params.offset).limit(params.page_size)
    result = await session.execute(paginated_query)
    items = list(result.scalars().all())

    total_pages = max(1, (total + params.page_size - 1) // params.page_size)

    return OffsetPage(
        items=items,
        total=total,
        page=params.page,
        page_size=params.page_size,
        total_pages=total_pages,
        has_next=params.page < total_pages,
        has_prev=params.page > 1,
    )


# ── Cursor-based Pagination ──────────────────────────────────────────────


class CursorParams(BaseModel):
    """Query parameters for cursor-based pagination."""

    cursor: str | None = Field(default=None, description="Opaque cursor for next page")
    limit: int = Field(default=20, ge=1, le=100, description="Items per page")


class CursorPage(BaseModel, Generic[T]):
    """Response wrapper for cursor-paginated results."""

    items: list[Any]
    next_cursor: str | None
    has_more: bool
    limit: int


def encode_cursor(data: dict[str, Any]) -> str:
    """Encode cursor data to an opaque string."""
    return base64.urlsafe_b64encode(json.dumps(data, default=str).encode()).decode()


def decode_cursor(cursor: str) -> dict[str, Any]:
    """Decode an opaque cursor string."""
    try:
        return json.loads(base64.urlsafe_b64decode(cursor.encode()).decode())  # type: ignore[no-any-return]
    except Exception:
        return {}


async def paginate_cursor(
    session: AsyncSession,
    query: Select,  # type: ignore[type-arg]
    params: CursorParams,
    order_column: Any,
    id_column: Any,
) -> CursorPage:  # type: ignore[type-arg]
    """Execute a query with cursor-based pagination.

    The cursor encodes the (order_value, id) of the last item.
    Requires a deterministic ordering — typically (created_at DESC, id DESC).
    """
    if params.cursor:
        cursor_data = decode_cursor(params.cursor)
        cursor_value = cursor_data.get("v")
        cursor_id = cursor_data.get("id")
        if cursor_value and cursor_id:
            query = query.where(
                (order_column < cursor_value)
                | ((order_column == cursor_value) & (id_column < cursor_id))
            )

    # Fetch one extra to detect if there are more
    query = query.order_by(order_column.desc(), id_column.desc()).limit(params.limit + 1)
    result = await session.execute(query)
    items = list(result.scalars().all())

    has_more = len(items) > params.limit
    if has_more:
        items = items[: params.limit]

    next_cursor = None
    if has_more and items:
        last = items[-1]
        next_cursor = encode_cursor({
            "v": str(getattr(last, order_column.key)),
            "id": str(last.id),
        })

    return CursorPage(
        items=items,
        next_cursor=next_cursor,
        has_more=has_more,
        limit=params.limit,
    )
