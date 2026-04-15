"""Target database connection manager.

Handles:
    - Creating / testing / deleting target database connections
    - Connection string encryption (Fernet symmetric encryption)
    - Connection pooling via SQLAlchemy async engines
    - SSH tunnel support (placeholder)

Supported databases: PostgreSQL, MySQL, SQLite, MSSQL, MariaDB, Oracle.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

import structlog
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    create_async_engine,
)

from src.config import get_settings
from src.errors.base import (
    ConnectionError as RDMConnectionError,
    ConnectionTestError,
    NotFoundError,
    ValidationError,
)
from src.models.connection import Connection, ConnectionRole, DatabaseType

logger = structlog.get_logger(__name__)

# ── Encryption ────────────────────────────────────────────────────────────

_fernet: Fernet | None = None


def _get_fernet() -> Fernet:
    """Return a Fernet instance derived from SECRET_KEY."""
    global _fernet
    if _fernet is None:
        settings = get_settings()
        # Derive a 32-byte URL-safe base64 key from the app secret
        import base64
        import hashlib

        key_bytes = hashlib.sha256(settings.SECRET_KEY.encode()).digest()
        _fernet = Fernet(base64.urlsafe_b64encode(key_bytes))
    return _fernet


def encrypt_value(plaintext: str) -> str:
    """Encrypt a plaintext string and return the Fernet token as UTF-8 string."""
    return _get_fernet().encrypt(plaintext.encode()).decode()


def decrypt_value(ciphertext: str) -> str:
    """Decrypt a Fernet token back to plaintext."""
    try:
        return _get_fernet().decrypt(ciphertext.encode()).decode()
    except InvalidToken as exc:
        raise ValidationError(
            "Failed to decrypt stored credential",
            code="RDM-2010",
            detail={"reason": "invalid_token"},
        ) from exc


# ── Driver map ────────────────────────────────────────────────────────────

_ASYNC_DRIVERS: dict[DatabaseType, str] = {
    DatabaseType.POSTGRESQL: "postgresql+asyncpg",
    DatabaseType.MYSQL: "mysql+aiomysql",
    DatabaseType.MARIADB: "mysql+aiomysql",
    DatabaseType.MSSQL: "mssql+aioodbc",
    DatabaseType.SQLITE: "sqlite+aiosqlite",
    DatabaseType.ORACLE: "oracle+oracledb",
}

_SYNC_DRIVERS: dict[DatabaseType, str] = {
    DatabaseType.POSTGRESQL: "postgresql+psycopg2",
    DatabaseType.MYSQL: "mysql+pymysql",
    DatabaseType.MARIADB: "mysql+pymysql",
    DatabaseType.MSSQL: "mssql+pyodbc",
    DatabaseType.SQLITE: "sqlite",
    DatabaseType.ORACLE: "oracle+oracledb",
}

_DEFAULT_PORTS: dict[DatabaseType, int] = {
    DatabaseType.POSTGRESQL: 5432,
    DatabaseType.MYSQL: 3306,
    DatabaseType.MARIADB: 3306,
    DatabaseType.MSSQL: 1433,
    DatabaseType.SQLITE: 0,
    DatabaseType.ORACLE: 1521,
}


def build_connection_url(
    db_type: DatabaseType,
    host: str,
    port: int,
    database_name: str,
    username: str,
    password: str,
    *,
    use_async: bool = True,
) -> str:
    """Build a SQLAlchemy connection URL for the given database type."""
    drivers = _ASYNC_DRIVERS if use_async else _SYNC_DRIVERS
    driver = drivers.get(db_type)
    if driver is None:
        raise ValidationError(
            f"Unsupported database type: {db_type.value}",
            code="RDM-2011",
        )

    if db_type == DatabaseType.SQLITE:
        return f"{driver}:///{database_name}"

    return f"{driver}://{username}:{password}@{host}:{port}/{database_name}"


# ── Target engine pool ────────────────────────────────────────────────────

_target_engines: dict[uuid.UUID, AsyncEngine] = {}


async def get_target_engine(connection: Connection) -> AsyncEngine:
    """Get or create an async engine for a target database connection."""
    if connection.id in _target_engines:
        return _target_engines[connection.id]

    password = decrypt_value(connection.password_encrypted)
    url = build_connection_url(
        db_type=connection.db_type,
        host=connection.host,
        port=connection.port,
        database_name=connection.database_name,
        username=connection.username,
        password=password,
        use_async=True,
    )

    engine = create_async_engine(
        url,
        echo=False,
        pool_size=5,
        max_overflow=5,
        pool_pre_ping=True,
        pool_recycle=300,
        pool_timeout=10,
    )
    _target_engines[connection.id] = engine
    logger.info(
        "target_engine_created",
        connection_id=str(connection.id),
        db_type=connection.db_type.value,
    )
    return engine


async def dispose_target_engine(connection_id: uuid.UUID) -> None:
    """Dispose a cached target engine and remove it from the pool."""
    engine = _target_engines.pop(connection_id, None)
    if engine:
        await engine.dispose()
        logger.info("target_engine_disposed", connection_id=str(connection_id))


async def dispose_all_target_engines() -> None:
    """Dispose all target engines — called during app shutdown."""
    for conn_id in list(_target_engines.keys()):
        await dispose_target_engine(conn_id)


# ── SSH Tunnel placeholder ────────────────────────────────────────────────


class SSHTunnelManager:
    """Placeholder for SSH tunnel support.

    Future implementation will use sshtunnel library to create tunnels
    before establishing the database connection.

    Config schema (stored in Connection.ssh_tunnel_config):
        {
            "ssh_host": "bastion.example.com",
            "ssh_port": 22,
            "ssh_username": "tunnel_user",
            "ssh_key_encrypted": "<fernet-token>",
            "remote_bind_host": "10.0.0.5",
            "remote_bind_port": 5432,
        }
    """

    async def create_tunnel(self, config: dict[str, Any]) -> tuple[str, int]:
        """Create an SSH tunnel and return (local_host, local_port).

        Not yet implemented — raises NotImplementedError.
        """
        raise NotImplementedError("SSH tunnel support is planned for a future release.")

    async def close_tunnel(self, local_port: int) -> None:
        """Close an SSH tunnel by local port."""
        raise NotImplementedError("SSH tunnel support is planned for a future release.")


ssh_tunnel_manager = SSHTunnelManager()


# ── CRUD operations ──────────────────────────────────────────────────────


async def create_connection(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    name: str,
    db_type: DatabaseType,
    host: str,
    port: int | None = None,
    database_name: str,
    username: str,
    password: str,
    role: ConnectionRole = ConnectionRole.SOURCE,
    description: str | None = None,
    ssl_enabled: bool = False,
    ssh_tunnel_config: dict[str, Any] | None = None,
    extra_params: dict[str, Any] | None = None,
) -> Connection:
    """Create a new database connection with encrypted credentials."""
    effective_port = port or _DEFAULT_PORTS.get(db_type, 5432)

    connection = Connection(
        workspace_id=workspace_id,
        name=name,
        description=description,
        db_type=db_type,
        role=role,
        host=host,
        port=effective_port,
        database_name=database_name,
        username=username,
        password_encrypted=encrypt_value(password),
        ssl_enabled=ssl_enabled,
        ssh_tunnel_config=ssh_tunnel_config,
        extra_params=extra_params,
    )
    session.add(connection)
    await session.flush()

    logger.info(
        "connection_created",
        connection_id=str(connection.id),
        name=name,
        db_type=db_type.value,
    )
    return connection


async def get_connection(
    session: AsyncSession,
    connection_id: uuid.UUID,
    *,
    workspace_id: uuid.UUID | None = None,
) -> Connection:
    """Fetch a connection by ID. Optionally scope to workspace."""
    query = select(Connection).where(
        Connection.id == connection_id,
        Connection.is_deleted == False,  # noqa: E712
    )
    if workspace_id:
        query = query.where(Connection.workspace_id == workspace_id)

    result = await session.execute(query)
    connection = result.scalar_one_or_none()

    if not connection:
        raise NotFoundError(
            f"Connection {connection_id} not found",
            code="RDM-2004",
        )
    return connection


async def list_connections(
    session: AsyncSession,
    workspace_id: uuid.UUID,
) -> list[Connection]:
    """List all active connections for a workspace."""
    query = (
        select(Connection)
        .where(
            Connection.workspace_id == workspace_id,
            Connection.is_deleted == False,  # noqa: E712
        )
        .order_by(Connection.created_at.desc())
    )
    result = await session.execute(query)
    return list(result.scalars().all())


async def delete_connection(
    session: AsyncSession,
    connection_id: uuid.UUID,
    *,
    workspace_id: uuid.UUID | None = None,
) -> None:
    """Soft-delete a connection and dispose its engine."""
    connection = await get_connection(
        session, connection_id, workspace_id=workspace_id
    )
    connection.is_deleted = True
    connection.deleted_at = datetime.now(timezone.utc)
    await session.flush()

    # Clean up engine pool
    await dispose_target_engine(connection_id)

    logger.info("connection_deleted", connection_id=str(connection_id))


async def test_connection(connection: Connection) -> dict[str, Any]:
    """Test connectivity to a target database. Returns status dict."""
    try:
        engine = await get_target_engine(connection)
        async with engine.connect() as conn:
            if connection.db_type in (DatabaseType.POSTGRESQL, DatabaseType.MARIADB):
                result = await conn.execute(text("SELECT version()"))
                version = result.scalar()
            elif connection.db_type == DatabaseType.MYSQL:
                result = await conn.execute(text("SELECT version()"))
                version = result.scalar()
            elif connection.db_type == DatabaseType.MSSQL:
                result = await conn.execute(text("SELECT @@VERSION"))
                version = result.scalar()
            elif connection.db_type == DatabaseType.SQLITE:
                result = await conn.execute(text("SELECT sqlite_version()"))
                version = result.scalar()
            else:
                result = await conn.execute(text("SELECT 1"))
                version = "connected"

        logger.info(
            "connection_test_success",
            connection_id=str(connection.id),
            db_type=connection.db_type.value,
        )
        return {
            "status": "connected",
            "database_type": connection.db_type.value,
            "version": str(version) if version else "unknown",
            "tested_at": datetime.now(timezone.utc).isoformat(),
        }
    except Exception as exc:
        logger.warning(
            "connection_test_failed",
            connection_id=str(connection.id),
            error=str(exc),
        )
        raise ConnectionTestError(
            f"Connection test failed: {exc}",
            detail={
                "database_type": connection.db_type.value,
                "host": connection.host,
                "port": connection.port,
            },
        ) from exc
