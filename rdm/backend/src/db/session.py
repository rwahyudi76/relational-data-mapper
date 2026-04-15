"""Async SQLAlchemy engine and session factory.

Connection pool defaults:
    pool_size=20, max_overflow=10, pool_pre_ping=True, pool_recycle=300
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from typing import Any

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from src.config import get_settings

_settings = get_settings()

async_engine = create_async_engine(
    _settings.DATABASE_URL,
    echo=_settings.DATABASE_ECHO,
    pool_size=_settings.DATABASE_POOL_MAX,
    max_overflow=_settings.DATABASE_POOL_OVERFLOW,
    pool_pre_ping=True,
    pool_recycle=_settings.DATABASE_POOL_RECYCLE,
    pool_timeout=30,
    # Asyncpg-specific: prepared statement cache
    connect_args={
        "server_settings": {"jit": "off"},
        "prepared_statement_cache_size": 0,
    },
)

AsyncSessionFactory = async_sessionmaker(
    bind=async_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency that yields an async session and ensures cleanup."""
    async with AsyncSessionFactory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def get_transactional_session() -> AsyncGenerator[AsyncSession, None]:
    """Yield a session inside an explicit BEGIN block for strict isolation."""
    async with AsyncSessionFactory() as session:
        async with session.begin():
            yield session
