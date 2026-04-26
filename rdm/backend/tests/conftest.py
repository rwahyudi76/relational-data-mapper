"""Shared test fixtures, factories, and test database setup.

Provides:
    - Async test client for FastAPI endpoints
    - In-memory SQLite test database
    - Authentication fixtures (test users, tokens)
    - Connection and mapping fixtures
    - Cleanup utilities
"""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Generator

# Ensure test environment
os.environ["RDM_ENV"] = "test"
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///test.db"
os.environ["SECRET_KEY"] = "test-secret-key-do-not-use-in-production"
os.environ["REDIS_URL"] = "redis://localhost:6379/15"


# ── Database Fixtures ────────────────────────────────────────────────────────


@pytest.fixture(scope="session")
def event_loop() -> Generator[asyncio.AbstractEventLoop, None, None]:
    """Create event loop for the test session."""
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest_asyncio.fixture(scope="session")
async def test_engine():
    """Create an async test database engine."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        echo=False,
    )
    # TODO: Import Base and create all tables
    # from src.db.base import Base
    # async with engine.begin() as conn:
    #     await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def db_session(test_engine) -> AsyncGenerator[AsyncSession, None]:
    """Provide a transactional database session that rolls back after each test."""
    session_factory = async_sessionmaker(test_engine, expire_on_commit=False)
    async with session_factory() as session:
        yield session
        await session.rollback()


# ── HTTP Client Fixtures ──────────────────────────────────────────────────────


@pytest_asyncio.fixture
async def client() -> AsyncGenerator[AsyncClient, None]:
    """Async HTTP client for testing API endpoints."""
    from src.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest_asyncio.fixture
async def auth_client(client: AsyncClient) -> AsyncClient:
    """Authenticated HTTP client with a test user token."""
    # TODO: Create test user and get JWT token
    # response = await client.post("/api/auth/register", json={...})
    # token = response.json()["access_token"]
    # client.headers["Authorization"] = f"Bearer {token}"
    client.headers["Authorization"] = "Bearer test-token-placeholder"
    return client


# ── Data Fixtures ─────────────────────────────────────────────────────────────


@pytest.fixture
def sample_connection_payload() -> dict:
    """Sample payload for creating a database connection."""
    return {
        "name": "Test PostgreSQL",
        "db_type": "postgresql",
        "host": "localhost",
        "port": 5432,
        "database": "test_db",
        "username": "test_user",
        "password": "test_password",
    }


@pytest.fixture
def sample_mapping_payload() -> dict:
    """Sample payload for creating a column mapping."""
    return {
        "name": "Test Mapping",
        "source_connection_id": str(uuid.uuid4()),
        "target_connection_id": str(uuid.uuid4()),
        "source_table": "users",
        "target_table": "customers",
        "columns": [
            {"source": "id", "target": "customer_id", "transform": None},
            {"source": "full_name", "target": "name", "transform": "uppercase"},
            {"source": "email", "target": "email_address", "transform": None},
        ],
    }


@pytest.fixture
def sample_csv_content() -> str:
    """Sample CSV content for file import tests."""
    return (
        "id,name,email,age,created_at\n"
        "1,Alice Smith,alice@example.com,30,2025-01-15\n"
        "2,Bob Jones,bob@example.com,25,2025-02-20\n"
        "3,Charlie Brown,charlie@example.com,35,2025-03-10\n"
        "4,,invalid-email,0,not-a-date\n"
        "5,Eve Wilson,eve@example.com,28,2025-04-05\n"
    )


@pytest.fixture
def sample_transform_rules() -> list[dict]:
    """Sample transformation rules for testing."""
    return [
        {"type": "uppercase", "source_column": "name", "target_column": "name"},
        {"type": "trim", "source_column": "email", "target_column": "email"},
        {"type": "to_integer", "source_column": "age", "target_column": "age"},
        {"type": "parse_date", "source_column": "created_at", "target_column": "created_at", "params": {"format": "%Y-%m-%d"}},
        {"type": "default_value", "source_column": "status", "target_column": "status", "params": {"default": "active"}},
    ]


# ── Utility Fixtures ──────────────────────────────────────────────────────────


@pytest.fixture
def fixed_uuid() -> str:
    """A deterministic UUID for snapshot testing."""
    return "12345678-1234-1234-1234-123456789012"


@pytest.fixture
def fixed_timestamp() -> datetime:
    """A deterministic timestamp for snapshot testing."""
    return datetime(2025, 6, 15, 12, 0, 0, tzinfo=UTC)
