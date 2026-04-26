"""Transaction helpers for controlled isolation levels and savepoints."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Literal

from sqlalchemy import text

from src.db.session import AsyncSessionFactory

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from sqlalchemy.ext.asyncio import AsyncSession

IsolationLevel = Literal[
    "READ COMMITTED",
    "REPEATABLE READ",
    "SERIALIZABLE",
]


@asynccontextmanager
async def transaction(
    isolation_level: IsolationLevel = "READ COMMITTED",
) -> AsyncGenerator[AsyncSession, None]:
    """Context manager providing a transactional session with configurable isolation.

    Usage:
        async with transaction("SERIALIZABLE") as session:
            session.add(my_model)
    """
    async with AsyncSessionFactory() as session:
        if isolation_level != "READ COMMITTED":
            await session.execute(
                text(f"SET TRANSACTION ISOLATION LEVEL {isolation_level}")
            )
        async with session.begin():
            yield session


@asynccontextmanager
async def savepoint(session: AsyncSession) -> AsyncGenerator[AsyncSession, None]:
    """Create a savepoint within an existing transaction.

    If the block raises, only the savepoint is rolled back — the outer
    transaction remains intact.
    """
    nested = await session.begin_nested()
    try:
        yield session
        await nested.commit()
    except Exception:
        await nested.rollback()
        raise
