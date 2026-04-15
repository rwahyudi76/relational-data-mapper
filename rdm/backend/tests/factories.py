"""Faker-based test data generators for RDM entities.

Provides factory functions for creating realistic test data
for connections, mappings, jobs, users, and transformation rules.
"""

from __future__ import annotations

import random
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from faker import Faker

fake = Faker()


# ── User Factories ────────────────────────────────────────────────────────────


def make_user(overrides: dict | None = None) -> dict:
    """Generate a fake user registration payload."""
    data = {
        "email": fake.unique.email(),
        "password": "SecureP@ss123!",
        "full_name": fake.name(),
        "company": fake.company(),
    }
    if overrides:
        data.update(overrides)
    return data


def make_users(count: int = 5) -> list[dict]:
    return [make_user() for _ in range(count)]


# ── Connection Factories ──────────────────────────────────────────────────────

DB_TYPES = ["postgresql", "mysql", "sqlite", "mongodb", "mssql"]


def make_connection(overrides: dict | None = None) -> dict:
    """Generate a fake database connection payload."""
    db_type = random.choice(DB_TYPES)
    data = {
        "id": str(uuid.uuid4()),
        "name": f"{fake.word().capitalize()} {db_type.upper()} DB",
        "db_type": db_type,
        "host": fake.ipv4() if db_type != "sqlite" else None,
        "port": {"postgresql": 5432, "mysql": 3306, "mssql": 1433, "mongodb": 27017, "sqlite": None}[db_type],
        "database": fake.word() + "_db",
        "username": fake.user_name() if db_type != "sqlite" else None,
        "password": fake.password() if db_type != "sqlite" else None,
        "ssl_enabled": random.choice([True, False]),
        "created_at": fake.date_time_this_year(tzinfo=timezone.utc).isoformat(),
    }
    if overrides:
        data.update(overrides)
    return data


# ── Schema Factories ──────────────────────────────────────────────────────────

COLUMN_TYPES = ["INTEGER", "VARCHAR(255)", "TEXT", "BOOLEAN", "TIMESTAMP", "DECIMAL(10,2)", "UUID", "JSONB"]


def make_column(overrides: dict | None = None) -> dict:
    """Generate a fake column definition."""
    data = {
        "name": fake.word().lower() + "_" + random.choice(["id", "name", "value", "count", "date", "status"]),
        "type": random.choice(COLUMN_TYPES),
        "nullable": random.choice([True, False]),
        "is_primary_key": False,
        "is_foreign_key": False,
        "default_value": None,
    }
    if overrides:
        data.update(overrides)
    return data


def make_table(name: str | None = None, column_count: int = 5) -> dict:
    """Generate a fake table schema."""
    table_name = name or fake.word().lower() + "s"
    columns = [make_column({"name": "id", "type": "UUID", "is_primary_key": True, "nullable": False})]
    columns += [make_column() for _ in range(column_count - 1)]
    return {
        "name": table_name,
        "schema": "public",
        "columns": columns,
        "row_count": random.randint(100, 100_000),
    }


# ── Mapping Factories ─────────────────────────────────────────────────────────

TRANSFORM_TYPES = [
    "uppercase", "lowercase", "trim", "to_integer", "to_float", "to_boolean",
    "parse_date", "default_value", "regex_replace", "concatenate", "split",
    "hash_sha256", "mask_email", "mask_phone",
]


def make_column_mapping(overrides: dict | None = None) -> dict:
    """Generate a fake column mapping."""
    data = {
        "source_column": fake.word().lower() + "_src",
        "target_column": fake.word().lower() + "_tgt",
        "transform": random.choice([None] + TRANSFORM_TYPES[:6]),
        "transform_params": {},
    }
    if overrides:
        data.update(overrides)
    return data


def make_mapping(overrides: dict | None = None) -> dict:
    """Generate a fake mapping payload."""
    data = {
        "id": str(uuid.uuid4()),
        "name": f"{fake.word().capitalize()} to {fake.word().capitalize()} Mapping",
        "source_connection_id": str(uuid.uuid4()),
        "target_connection_id": str(uuid.uuid4()),
        "source_table": fake.word().lower() + "s",
        "target_table": fake.word().lower() + "s",
        "columns": [make_column_mapping() for _ in range(random.randint(3, 10))],
        "dedup_strategy": random.choice(["insert_skip", "upsert", None]),
        "batch_size": random.choice([100, 500, 1000]),
        "created_at": fake.date_time_this_year(tzinfo=timezone.utc).isoformat(),
    }
    if overrides:
        data.update(overrides)
    return data


# ── Job Factories ─────────────────────────────────────────────────────────────


def make_job(overrides: dict | None = None) -> dict:
    """Generate a fake job status response."""
    total = random.randint(100, 10_000)
    processed = random.randint(0, total)
    errors = random.randint(0, min(processed, 50))
    data = {
        "id": str(uuid.uuid4()),
        "mapping_id": str(uuid.uuid4()),
        "status": random.choice(["pending", "running", "completed", "failed"]),
        "total_rows": total,
        "processed_rows": processed,
        "error_count": errors,
        "skip_count": random.randint(0, 10),
        "batch_size": 500,
        "started_at": fake.date_time_this_year(tzinfo=timezone.utc).isoformat(),
        "completed_at": None,
        "duration_seconds": random.uniform(1.0, 300.0),
    }
    if overrides:
        data.update(overrides)
    return data


def make_job_error(overrides: dict | None = None) -> dict:
    """Generate a fake job error row."""
    data = {
        "row_index": random.randint(1, 10_000),
        "column": fake.word().lower(),
        "error_type": random.choice(["VALIDATION", "TRANSFORMATION", "FK_NOT_FOUND", "DUPLICATE", "DB_ERROR"]),
        "message": fake.sentence(),
        "severity": random.choice(["warning", "error", "critical"]),
        "source_value": fake.word(),
    }
    if overrides:
        data.update(overrides)
    return data


# ── Row Data Factories ────────────────────────────────────────────────────────


def make_row(columns: list[str] | None = None) -> dict:
    """Generate a fake data row."""
    if columns is None:
        columns = ["id", "name", "email", "age", "created_at"]
    generators: dict[str, Any] = {
        "id": lambda: random.randint(1, 100_000),
        "name": lambda: fake.name(),
        "email": lambda: fake.email(),
        "age": lambda: random.randint(18, 80),
        "created_at": lambda: fake.date_this_year().isoformat(),
        "status": lambda: random.choice(["active", "inactive", "pending"]),
        "amount": lambda: round(random.uniform(10, 10_000), 2),
        "is_active": lambda: random.choice([True, False]),
    }
    row: dict[str, Any] = {}
    for col in columns:
        gen = generators.get(col, lambda: fake.word())
        row[col] = gen()
    return row


def make_rows(count: int = 100, columns: list[str] | None = None) -> list[dict]:
    """Generate multiple fake data rows."""
    return [make_row(columns) for _ in range(count)]


def make_csv_rows(count: int = 100) -> str:
    """Generate CSV content with fake data."""
    columns = ["id", "name", "email", "age", "created_at"]
    rows = make_rows(count, columns)
    header = ",".join(columns)
    lines = [header]
    for row in rows:
        lines.append(",".join(str(row[c]) for c in columns))
    return "\n".join(lines)
