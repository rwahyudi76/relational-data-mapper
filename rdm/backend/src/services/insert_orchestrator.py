"""Nested Insert Orchestrator.

Builds a dependency graph from mapping config, executes inserts in topological
order, captures returned IDs, and passes them to child inserts as FK values.
Supports transaction wrapping, batch optimization, and N-level nesting.

Error codes: RDM-3140..RDM-3159
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import text

from src.services.relationship_handler import (
    ForeignKeyRelation,
    RelationshipHandler,
    relationship_handler,
)

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)


@dataclass
class TableInsertConfig:
    """Configuration for inserting into one table."""

    table: str
    columns: list[str]
    rows: list[dict[str, Any]]
    pk_column: str = "id"
    fk_mappings: dict[str, FKMapping] = field(default_factory=dict)
    batch_size: int = 500


@dataclass(frozen=True)
class FKMapping:
    """Maps a column in the child table to a parent table's PK."""

    parent_table: str
    parent_pk_column: str
    child_fk_column: str
    match_column: str | None = None  # If set, match on this column instead of row order


@dataclass
class InsertResult:
    """Result of a table insert operation."""

    table: str
    rows_inserted: int = 0
    rows_skipped: int = 0
    returned_ids: list[Any] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def success(self) -> bool:
        return len(self.errors) == 0


@dataclass
class OrchestratorResult:
    """Full result of the orchestrated insert operation."""

    table_results: dict[str, InsertResult] = field(default_factory=dict)
    insert_order: list[str] = field(default_factory=list)
    total_inserted: int = 0
    total_errors: int = 0
    success: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "insert_order": self.insert_order,
            "total_inserted": self.total_inserted,
            "total_errors": self.total_errors,
            "success": self.success,
            "tables": {
                table: {
                    "rows_inserted": r.rows_inserted,
                    "rows_skipped": r.rows_skipped,
                    "returned_ids_count": len(r.returned_ids),
                    "errors": r.errors,
                }
                for table, r in self.table_results.items()
            },
        }


class InsertOrchestrator:
    """Orchestrate nested multi-table inserts with FK resolution."""

    def __init__(
        self,
        rel_handler: RelationshipHandler | None = None,
    ) -> None:
        self._rel_handler = rel_handler or relationship_handler
        self._returned_ids: dict[str, list[Any]] = defaultdict(list)
        self._lookup_maps: dict[str, dict[Any, Any]] = {}

    # ── Dependency Graph from Config ──────────────────────────────────────

    def build_insert_order(
        self,
        configs: list[TableInsertConfig],
    ) -> list[str]:
        """Determine insertion order from FK mappings in the configs.

        Returns:
            Ordered list of table names.
        """
        relations: list[ForeignKeyRelation] = []
        tables = {c.table for c in configs}

        for config in configs:
            for _col, fk in config.fk_mappings.items():
                relations.append(
                    ForeignKeyRelation(
                        source_table=config.table,
                        source_column=fk.child_fk_column,
                        target_table=fk.parent_table,
                        target_column=fk.parent_pk_column,
                    )
                )

        graph = self._rel_handler.build_dependency_graph(relations, tables)
        return self._rel_handler.topological_sort(graph)

    # ── Execute Orchestrated Inserts ──────────────────────────────────────

    async def execute(
        self,
        session: AsyncSession,
        configs: list[TableInsertConfig],
        *,
        dialect: str = "postgresql",
    ) -> OrchestratorResult:
        """Execute all inserts in dependency order within a transaction.

        1. Build topological order.
        2. For each table in order:
           a. Resolve FK values from parent returned IDs.
           b. Insert in batches.
           c. Capture returned IDs.

        The caller should wrap this in a transaction context.
        """
        result = OrchestratorResult()
        self._returned_ids.clear()
        self._lookup_maps.clear()

        config_map = {c.table: c for c in configs}
        insert_order = self.build_insert_order(configs)
        result.insert_order = insert_order

        logger.info(
            "orchestrator_starting",
            insert_order=insert_order,
            table_count=len(insert_order),
        )

        for table in insert_order:
            config = config_map.get(table)
            if config is None:
                # Table is a dependency but not in our config (e.g., already populated)
                continue

            try:
                table_result = await self._insert_table(
                    session, config, dialect=dialect
                )
                result.table_results[table] = table_result
                result.total_inserted += table_result.rows_inserted

                if not table_result.success:
                    result.total_errors += len(table_result.errors)
                    result.success = False
                    logger.error(
                        "table_insert_failed",
                        table=table,
                        errors=table_result.errors,
                    )
                    break  # Stop on failure within transaction

            except Exception as exc:
                error_msg = f"Insert failed for {table}: {exc}"
                logger.error("orchestrator_error", table=table, error=str(exc))
                result.table_results[table] = InsertResult(
                    table=table, errors=[error_msg]
                )
                result.total_errors += 1
                result.success = False
                raise  # Re-raise so transaction rolls back

        logger.info(
            "orchestrator_complete",
            success=result.success,
            total_inserted=result.total_inserted,
            total_errors=result.total_errors,
        )

        return result

    # ── Internal: Single Table Insert ─────────────────────────────────────

    async def _insert_table(
        self,
        session: AsyncSession,
        config: TableInsertConfig,
        *,
        dialect: str = "postgresql",
    ) -> InsertResult:
        """Insert rows for a single table, resolving FK values first."""
        table_result = InsertResult(table=config.table)

        # Resolve FK values from parent returned IDs
        rows = self._resolve_fk_values(config)

        if not rows:
            logger.info("no_rows_to_insert", table=config.table)
            return table_result

        # Batch insert
        for batch_start in range(0, len(rows), config.batch_size):
            batch = rows[batch_start : batch_start + config.batch_size]
            returned_ids = await self._execute_batch_insert(
                session, config.table, config.columns, config.pk_column,
                batch, dialect=dialect,
            )
            table_result.rows_inserted += len(batch)
            table_result.returned_ids.extend(returned_ids)

        # Store returned IDs for child tables
        self._returned_ids[config.table] = table_result.returned_ids

        logger.info(
            "table_insert_complete",
            table=config.table,
            rows_inserted=table_result.rows_inserted,
            ids_captured=len(table_result.returned_ids),
        )

        return table_result

    def _resolve_fk_values(
        self,
        config: TableInsertConfig,
    ) -> list[dict[str, Any]]:
        """Resolve FK columns in rows using parent returned IDs."""
        rows = list(config.rows)  # shallow copy

        for _col, fk_mapping in config.fk_mappings.items():
            parent_ids = self._returned_ids.get(fk_mapping.parent_table, [])

            if not parent_ids:
                logger.warning(
                    "no_parent_ids_for_fk",
                    table=config.table,
                    fk_column=fk_mapping.child_fk_column,
                    parent_table=fk_mapping.parent_table,
                )
                continue

            if fk_mapping.match_column:
                # Build lookup: match_column_value -> parent_id
                lookup = self._lookup_maps.get(fk_mapping.parent_table, {})
                for row in rows:
                    match_val = row.get(fk_mapping.match_column)
                    resolved_id = lookup.get(match_val)
                    if resolved_id is not None:
                        row[fk_mapping.child_fk_column] = resolved_id
            else:
                # Positional mapping: row N in child gets parent_id[N]
                for i, row in enumerate(rows):
                    if i < len(parent_ids):
                        row[fk_mapping.child_fk_column] = parent_ids[i]

        return rows

    async def _execute_batch_insert(
        self,
        session: AsyncSession,
        table: str,
        columns: list[str],
        pk_column: str,
        rows: list[dict[str, Any]],
        *,
        dialect: str = "postgresql",
    ) -> list[Any]:
        """Execute a batch INSERT and return generated PKs.

        Uses RETURNING clause for PostgreSQL. For MySQL, uses LAST_INSERT_ID.
        """
        if not rows:
            return []

        col_list = ", ".join(columns)
        placeholders = ", ".join(f":{c}" for c in columns)
        returned_ids: list[Any] = []

        if dialect == "postgresql":
            sql = (
                f"INSERT INTO {table} ({col_list}) "
                f"VALUES ({placeholders}) "
                f"RETURNING {pk_column}"
            )
            for row in rows:
                result = await session.execute(text(sql), row)
                pk = result.scalar()
                if pk is not None:
                    returned_ids.append(pk)

        elif dialect == "mysql":
            sql = (
                f"INSERT INTO {table} ({col_list}) "
                f"VALUES ({placeholders})"
            )
            for row in rows:
                result = await session.execute(text(sql), row)
                # MySQL: get auto-increment ID
                pk = result.lastrowid
                if pk is not None:
                    returned_ids.append(pk)

        else:
            raise ValueError(f"Unsupported dialect: {dialect}")

        return returned_ids

    # ── Lookup Map Registration ───────────────────────────────────────────

    def register_lookup_map(
        self,
        table: str,
        lookup: dict[Any, Any],
    ) -> None:
        """Register a lookup map for FK resolution by match column.

        This is used when parent rows were pre-existing and their IDs
        need to be looked up by a business key rather than positional mapping.
        """
        self._lookup_maps[table] = lookup

    def clear_state(self) -> None:
        """Reset all internal state for a fresh orchestration run."""
        self._returned_ids.clear()
        self._lookup_maps.clear()


# Module-level singleton
insert_orchestrator = InsertOrchestrator()
