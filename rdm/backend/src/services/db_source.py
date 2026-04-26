"""Database source connector.

Connect to external PostgreSQL/MySQL databases, execute SELECT queries,
and stream results in batches.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any
from urllib.parse import quote_plus

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from src.errors import ConnectionError, ValidationError
from src.services.google_auth import decrypt_token

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

logger = structlog.get_logger(__name__)

# Driver mapping
_ASYNC_DRIVERS = {
    "postgresql": "postgresql+asyncpg",
    "mysql": "mysql+aiomysql",
}

# Safety: only allow SELECT statements
_FORBIDDEN_KEYWORDS = {
    "INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "CREATE",
    "TRUNCATE", "GRANT", "REVOKE", "EXEC", "EXECUTE",
}

DEFAULT_BATCH_SIZE = 1000
QUERY_TIMEOUT_SECONDS = 60


def _validate_query(query: str) -> None:
    """Ensure the query is a read-only SELECT statement."""
    stripped = query.strip().rstrip(";").upper()

    # Must start with SELECT or WITH (CTE)
    if not (stripped.startswith("SELECT") or stripped.startswith("WITH")):
        raise ValidationError(
            message="Only SELECT queries are allowed for source connectors",
            error_code="RDM-5030",
        )

    # Check for forbidden keywords (basic guard — not a full SQL parser)
    tokens = set(stripped.split())
    forbidden_found = tokens & _FORBIDDEN_KEYWORDS
    if forbidden_found:
        raise ValidationError(
            message=f"Query contains forbidden keywords: {', '.join(forbidden_found)}",
            error_code="RDM-5031",
        )


def build_connection_url(
    db_type: str,
    host: str,
    port: int,
    database: str,
    username: str,
    password: str,
    ssl_enabled: bool = False,
) -> str:
    """Build an async SQLAlchemy connection URL.

    Args:
        db_type: 'postgresql' or 'mysql'.
        host, port, database, username, password: Connection params.
        ssl_enabled: Whether to enable SSL.

    Returns:
        Connection URL string.
    """
    driver = _ASYNC_DRIVERS.get(db_type)
    if not driver:
        raise ValidationError(
            message=f"Unsupported database type: {db_type}. Supported: {list(_ASYNC_DRIVERS.keys())}",
            error_code="RDM-5032",
        )

    encoded_password = quote_plus(password)
    url = f"{driver}://{username}:{encoded_password}@{host}:{port}/{database}"

    if ssl_enabled:
        url += "?ssl=true"

    return url


class DatabaseSourceConnector:
    """Connects to external databases and executes read-only queries."""

    async def test_connection(
        self,
        db_type: str,
        host: str,
        port: int,
        database: str,
        username: str,
        encrypted_password: str,
        ssl_enabled: bool = False,
    ) -> dict[str, Any]:
        """Test connectivity to an external database.

        Returns:
            Dict with 'connected', 'latency_ms', 'server_version'.
        """
        password = decrypt_token(encrypted_password)
        url = build_connection_url(db_type, host, port, database, username, password, ssl_enabled)

        engine = create_async_engine(url, pool_size=1, max_overflow=0, pool_timeout=10)

        try:
            import time
            start = time.monotonic()

            async with engine.connect() as conn:
                if db_type == "postgresql":
                    result = await conn.execute(text("SELECT version()"))
                else:
                    result = await conn.execute(text("SELECT VERSION()"))

                row = result.fetchone()
                version = str(row[0]) if row else "unknown"

            latency_ms = round((time.monotonic() - start) * 1000, 2)

            logger.info(
                "db_source_test_success",
                db_type=db_type,
                host=host,
                latency_ms=latency_ms,
            )

            return {
                "connected": True,
                "latency_ms": latency_ms,
                "server_version": version,
            }

        except Exception as exc:
            logger.error(
                "db_source_test_failed",
                db_type=db_type,
                host=host,
                error=str(exc),
            )
            return {
                "connected": False,
                "latency_ms": None,
                "server_version": None,
                "error": str(exc),
            }

        finally:
            await engine.dispose()

    async def execute_query(
        self,
        db_type: str,
        host: str,
        port: int,
        database: str,
        username: str,
        encrypted_password: str,
        query: str,
        ssl_enabled: bool = False,
        limit: int = 10000,
    ) -> dict[str, Any]:
        """Execute a SELECT query and return results.

        Args:
            query: SQL SELECT query.
            limit: Maximum rows to return.

        Returns:
            Dict with 'columns', 'rows', 'row_count'.
        """
        _validate_query(query)
        password = decrypt_token(encrypted_password)
        url = build_connection_url(db_type, host, port, database, username, password, ssl_enabled)

        engine = create_async_engine(url, pool_size=1, max_overflow=0, pool_timeout=10)

        try:
            async with engine.connect() as conn:
                # Add LIMIT if not already present
                stripped = query.strip().rstrip(";").upper()
                if "LIMIT" not in stripped:
                    query = f"{query.strip().rstrip(';')} LIMIT {limit}"

                result = await asyncio.wait_for(
                    conn.execute(text(query)),
                    timeout=QUERY_TIMEOUT_SECONDS,
                )

                columns = list(result.keys())
                rows = [list(row) for row in result.fetchall()]

                logger.info(
                    "db_source_query_executed",
                    db_type=db_type,
                    rows=len(rows),
                    columns=len(columns),
                )

                return {
                    "columns": columns,
                    "rows": rows,
                    "row_count": len(rows),
                }

        except TimeoutError as err:
            raise ConnectionError(
                message=f"Query timed out after {QUERY_TIMEOUT_SECONDS}s",
                error_code="RDM-2030",
            ) from err
        except Exception as exc:
            raise ConnectionError(
                message=f"Query execution failed: {exc}",
                error_code="RDM-2031",
            ) from exc
        finally:
            await engine.dispose()

    async def stream_query(
        self,
        db_type: str,
        host: str,
        port: int,
        database: str,
        username: str,
        encrypted_password: str,
        query: str,
        ssl_enabled: bool = False,
        batch_size: int = DEFAULT_BATCH_SIZE,
    ) -> AsyncGenerator[dict[str, Any], None]:
        """Stream query results in batches.

        Yields:
            Dict per batch with 'batch_index', 'columns', 'rows', 'rows_in_batch'.
        """
        _validate_query(query)
        password = decrypt_token(encrypted_password)
        url = build_connection_url(db_type, host, port, database, username, password, ssl_enabled)

        engine = create_async_engine(url, pool_size=1, max_overflow=0, pool_timeout=10)

        try:
            async with engine.connect() as conn:
                result = await conn.stream(text(query))
                columns = list(result.keys())

                batch: list[list[Any]] = []
                batch_index = 0

                async for row in result:
                    batch.append(list(row))

                    if len(batch) >= batch_size:
                        yield {
                            "batch_index": batch_index,
                            "columns": columns,
                            "rows": batch,
                            "rows_in_batch": len(batch),
                        }
                        batch = []
                        batch_index += 1

                # Yield remaining rows
                if batch:
                    yield {
                        "batch_index": batch_index,
                        "columns": columns,
                        "rows": batch,
                        "rows_in_batch": len(batch),
                    }

        finally:
            await engine.dispose()

    async def list_tables(
        self,
        db_type: str,
        host: str,
        port: int,
        database: str,
        username: str,
        encrypted_password: str,
        ssl_enabled: bool = False,
    ) -> list[dict[str, str]]:
        """List all tables in the connected database.

        Returns:
            List of dicts with 'schema', 'table_name'.
        """
        password = decrypt_token(encrypted_password)
        url = build_connection_url(db_type, host, port, database, username, password, ssl_enabled)

        engine = create_async_engine(url, pool_size=1, max_overflow=0, pool_timeout=10)

        try:
            async with engine.connect() as conn:
                if db_type == "postgresql":
                    query = text(
                        "SELECT table_schema, table_name FROM information_schema.tables "
                        "WHERE table_schema NOT IN ('pg_catalog', 'information_schema') "
                        "ORDER BY table_schema, table_name"
                    )
                else:
                    query = text(
                        "SELECT table_schema, table_name FROM information_schema.tables "
                        "WHERE table_schema = :db ORDER BY table_name"
                    )
                    query = query.bindparams(db=database)

                result = await conn.execute(query)
                return [
                    {"schema": row[0], "table_name": row[1]}
                    for row in result.fetchall()
                ]

        finally:
            await engine.dispose()


# Module-level singleton
db_source_connector = DatabaseSourceConnector()
