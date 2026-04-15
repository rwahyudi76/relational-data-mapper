"""Dynamic filtering helpers for SQLAlchemy queries.

Translates query parameters into SQLAlchemy WHERE clauses.

Usage:
    filters = FilterParams(
        search="acme",
        status="active",
        sort_by="created_at",
        sort_order="desc",
    )
    query = apply_filters(select(Project), Project, filters)
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import Select, String, and_, cast, or_


class FilterParams(BaseModel):
    """Generic query filter parameters."""

    search: str | None = Field(default=None, description="Full-text search term")
    status: str | None = Field(default=None, description="Filter by status")
    sort_by: str = Field(default="created_at", description="Column to sort by")
    sort_order: str = Field(default="desc", pattern="^(asc|desc)$", description="Sort direction")

    # Date range
    created_after: str | None = Field(default=None, description="ISO date string")
    created_before: str | None = Field(default=None, description="ISO date string")


def apply_filters(
    query: Select,  # type: ignore[type-arg]
    model: Any,
    filters: FilterParams,
    *,
    searchable_columns: list[str] | None = None,
) -> Select:  # type: ignore[type-arg]
    """Apply filter parameters to a SQLAlchemy query.

    Args:
        query: Base SELECT query
        model: SQLAlchemy model class
        filters: Filter parameters from request
        searchable_columns: Column names to include in text search
    """
    conditions = []

    # Soft delete filter (always applied if model has is_deleted)
    if hasattr(model, "is_deleted"):
        conditions.append(model.is_deleted == False)  # noqa: E712

    # Status filter
    if filters.status and hasattr(model, "status"):
        conditions.append(model.status == filters.status)

    # Text search
    if filters.search and searchable_columns:
        search_term = f"%{filters.search.lower()}%"
        search_conditions = []
        for col_name in searchable_columns:
            col = getattr(model, col_name, None)
            if col is not None:
                search_conditions.append(cast(col, String).ilike(search_term))
        if search_conditions:
            conditions.append(or_(*search_conditions))

    # Date range
    if filters.created_after and hasattr(model, "created_at"):
        conditions.append(model.created_at >= filters.created_after)
    if filters.created_before and hasattr(model, "created_at"):
        conditions.append(model.created_at <= filters.created_before)

    # Apply conditions
    if conditions:
        query = query.where(and_(*conditions))

    # Sorting
    sort_column = getattr(model, filters.sort_by, None)
    if sort_column is not None:
        if filters.sort_order == "desc":
            query = query.order_by(sort_column.desc())
        else:
            query = query.order_by(sort_column.asc())

    return query
