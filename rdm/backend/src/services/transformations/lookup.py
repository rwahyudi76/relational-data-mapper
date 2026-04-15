"""Lookup enrichment — enrich row data from external tables or cached data.

Supports:
- In-memory lookup from a dict / list of dicts
- Cached lookups with TTL
- Configurable fallback on miss: null, default value, or raise error
"""

from __future__ import annotations

import time
from enum import Enum
from typing import Any

import structlog
from pydantic import BaseModel, Field

from src.errors import TransformationError

logger = structlog.get_logger(__name__)


class MissStrategy(str, Enum):
    NULL = "null"
    DEFAULT = "default"
    ERROR = "error"
    SKIP = "skip"


class LookupTable:
    """A lookup table backed by a dict for O(1) key resolution."""

    def __init__(
        self,
        data: dict[str, Any],
        *,
        return_field: str | None = None,
        miss_strategy: MissStrategy = MissStrategy.NULL,
        default_value: Any = None,
        case_sensitive: bool = True,
        ttl_seconds: int = 0,
    ) -> None:
        self._case_sensitive = case_sensitive
        self._return_field = return_field
        self._miss_strategy = miss_strategy
        self._default_value = default_value
        self._ttl_seconds = ttl_seconds
        self._created_at = time.monotonic()

        if case_sensitive:
            self._data = dict(data)
        else:
            self._data = {str(k).lower(): v for k, v in data.items()}

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> LookupTable:
        """Build a LookupTable from a pipeline step config dict."""
        data = config.get("data", {})

        # If data is a list of records, convert to dict using key_field -> value_field
        if isinstance(data, list) and data:
            key_field = config.get("key_field", "key")
            value_field = config.get("value_field")
            converted: dict[str, Any] = {}
            for record in data:
                k = str(record.get(key_field, ""))
                if value_field:
                    converted[k] = record.get(value_field)
                else:
                    converted[k] = record
            data = converted

        return cls(
            data=data,
            return_field=config.get("return_field"),
            miss_strategy=MissStrategy(config.get("miss_strategy", "null")),
            default_value=config.get("default_value"),
            case_sensitive=config.get("case_sensitive", True),
            ttl_seconds=config.get("ttl_seconds", 0),
        )

    @property
    def is_expired(self) -> bool:
        if self._ttl_seconds <= 0:
            return False
        return (time.monotonic() - self._created_at) > self._ttl_seconds

    @property
    def size(self) -> int:
        return len(self._data)

    def lookup(self, key: Any) -> Any:
        """Lookup a value by key. Applies miss strategy if not found."""
        if self.is_expired:
            logger.warning("lookup_table_expired", ttl=self._ttl_seconds)

        lookup_key = str(key) if self._case_sensitive else str(key).lower()
        value = self._data.get(lookup_key)

        if value is not None:
            if self._return_field and isinstance(value, dict):
                return value.get(self._return_field)
            return value

        # Key not found — apply miss strategy
        return self._handle_miss(key)

    def _handle_miss(self, key: Any) -> Any:
        if self._miss_strategy == MissStrategy.NULL:
            return None
        if self._miss_strategy == MissStrategy.DEFAULT:
            return self._default_value
        if self._miss_strategy == MissStrategy.ERROR:
            raise TransformationError(
                f"Lookup miss: key '{key}' not found",
                detail={"key": str(key), "table_size": self.size},
            )
        if self._miss_strategy == MissStrategy.SKIP:
            return key  # Return original value
        return None

    def bulk_lookup(self, keys: list[Any]) -> list[Any]:
        """Lookup multiple keys at once."""
        return [self.lookup(k) for k in keys]

    def to_dict(self) -> dict[str, Any]:
        return {
            "size": self.size,
            "case_sensitive": self._case_sensitive,
            "miss_strategy": self._miss_strategy.value,
            "default_value": self._default_value,
            "ttl_seconds": self._ttl_seconds,
            "expired": self.is_expired,
        }


# ---------------------------------------------------------------------------
# Cache layer for reusable lookup tables
# ---------------------------------------------------------------------------

class LookupCache:
    """In-process cache for frequently used lookup tables."""

    _instance: LookupCache | None = None

    def __init__(self) -> None:
        self._tables: dict[str, LookupTable] = {}

    @classmethod
    def get(cls) -> LookupCache:
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def register(self, name: str, table: LookupTable) -> None:
        self._tables[name] = table
        logger.info("lookup_table_registered", name=name, size=table.size)

    def get_table(self, name: str) -> LookupTable | None:
        table = self._tables.get(name)
        if table and table.is_expired:
            del self._tables[name]
            logger.info("lookup_table_expired_removed", name=name)
            return None
        return table

    def remove(self, name: str) -> None:
        self._tables.pop(name, None)

    def clear(self) -> None:
        self._tables.clear()

    def list_tables(self) -> list[dict[str, Any]]:
        result = []
        for name, table in self._tables.items():
            info = table.to_dict()
            info["name"] = name
            result.append(info)
        return result
