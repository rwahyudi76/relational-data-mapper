"""Self-Referential FK Handler.

Handles tables where a FK column references the same table's PK
(e.g., employees.manager_id -> employees.id). Supports detection,
parent-before-child ordering, and multi-pass insert strategies.

Error codes: RDM-3200..RDM-3219
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import text

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from src.services.relationship_handler import ForeignKeyRelation

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class SelfRefColumn:
    """A self-referential FK column within a table."""

    table: str
    fk_column: str
    pk_column: str
    constraint_name: str | None = None
    is_nullable: bool = False


@dataclass
class InsertPass:
    """A single pass of rows to insert for self-referential data."""

    pass_number: int
    rows: list[dict[str, Any]] = field(default_factory=list)
    description: str = ""


@dataclass
class SelfRefInsertResult:
    """Result of a multi-pass self-referential insert."""

    table: str
    total_rows: int = 0
    total_passes: int = 0
    rows_per_pass: list[int] = field(default_factory=list)
    orphan_rows: list[dict[str, Any]] = field(default_factory=list)
    id_mapping: dict[Any, Any] = field(default_factory=dict)
    success: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "table": self.table,
            "total_rows": self.total_rows,
            "total_passes": self.total_passes,
            "rows_per_pass": self.rows_per_pass,
            "orphan_count": len(self.orphan_rows),
            "success": self.success,
        }


class SelfRefHandler:
    """Handle self-referencing FK relationships within a single table."""

    # ── Detection ─────────────────────────────────────────────────────────

    @staticmethod
    def detect_self_refs(
        relations: list[ForeignKeyRelation],
    ) -> list[SelfRefColumn]:
        """Find all self-referential FK relationships."""
        self_refs: list[SelfRefColumn] = []

        for rel in relations:
            if rel.is_self_referential:
                self_refs.append(
                    SelfRefColumn(
                        table=rel.source_table,
                        fk_column=rel.source_column,
                        pk_column=rel.target_column,
                        constraint_name=rel.constraint_name,
                        is_nullable=rel.is_nullable,
                    )
                )

        if self_refs:
            logger.info(
                "self_referential_fks_detected",
                count=len(self_refs),
                tables=list({sr.table for sr in self_refs}),
            )

        return self_refs

    # ── Row Ordering ──────────────────────────────────────────────────────

    def order_rows_for_insert(
        self,
        rows: list[dict[str, Any]],
        self_ref: SelfRefColumn,
        *,
        source_pk_column: str | None = None,
    ) -> list[InsertPass]:
        """Order rows so parents are inserted before children.

        Uses BFS-like level ordering. Root rows (FK is NULL) come first,
        then their children, then grandchildren, etc.

        Args:
            rows: All rows to insert.
            self_ref: The self-referential column info.
            source_pk_column: The source data's PK column (business key).
                If None, uses the same as self_ref.pk_column.

        Returns:
            Ordered list of InsertPass objects.
        """
        pk_col = source_pk_column or self_ref.pk_column
        fk_col = self_ref.fk_column

        # Build parent -> children mapping
        children_of: dict[Any, list[dict[str, Any]]] = defaultdict(list)
        roots: list[dict[str, Any]] = []
        all_pks: set[Any] = set()

        for row in rows:
            pk_val = row.get(pk_col)
            fk_val = row.get(fk_col)

            if pk_val is not None:
                all_pks.add(pk_val)

            if fk_val is None:
                roots.append(row)
            else:
                children_of[fk_val].append(row)

        # BFS level-order traversal
        passes: list[InsertPass] = []
        visited_pks: set[Any] = set()

        if roots:
            pass_0 = InsertPass(
                pass_number=0,
                rows=roots,
                description="Root rows (no parent reference)",
            )
            passes.append(pass_0)
            for row in roots:
                pk_val = row.get(pk_col)
                if pk_val is not None:
                    visited_pks.add(pk_val)

        # Process levels
        current_level_pks = {row.get(pk_col) for row in roots if row.get(pk_col)}
        pass_num = 1

        while current_level_pks:
            next_level_rows: list[dict[str, Any]] = []
            next_level_pks: set[Any] = set()

            for parent_pk in current_level_pks:
                for child in children_of.get(parent_pk, []):
                    child_pk = child.get(pk_col)
                    if child_pk not in visited_pks:
                        next_level_rows.append(child)
                        if child_pk is not None:
                            visited_pks.add(child_pk)
                            next_level_pks.add(child_pk)

            if next_level_rows:
                passes.append(InsertPass(
                    pass_number=pass_num,
                    rows=next_level_rows,
                    description=f"Level {pass_num} children",
                ))
                pass_num += 1

            current_level_pks = next_level_pks

        # Detect orphans: rows whose parent PK is not in the dataset
        orphans: list[dict[str, Any]] = []
        for row in rows:
            pk_val = row.get(pk_col)
            if pk_val not in visited_pks:
                orphans.append(row)

        if orphans:
            logger.warning(
                "self_ref_orphan_rows_detected",
                table=self_ref.table,
                orphan_count=len(orphans),
            )
            passes.append(InsertPass(
                pass_number=pass_num,
                rows=orphans,
                description="Orphan rows (parent not in dataset)",
            ))

        logger.info(
            "self_ref_ordering_complete",
            table=self_ref.table,
            total_rows=len(rows),
            passes=len(passes),
            rows_per_pass=[len(p.rows) for p in passes],
        )

        return passes

    # ── Multi-Pass Insert ─────────────────────────────────────────────────

    async def execute_multi_pass_insert(
        self,
        session: AsyncSession,
        passes: list[InsertPass],
        self_ref: SelfRefColumn,
        columns: list[str],
        *,
        source_pk_column: str | None = None,
        dialect: str = "postgresql",
        batch_size: int = 500,
    ) -> SelfRefInsertResult:
        """Execute a multi-pass insert for self-referential data.

        Each pass inserts rows whose parents were inserted in a previous pass.
        The FK values are resolved using an ID mapping built during insertion.

        Args:
            session: Database session (should be within a transaction).
            passes: Ordered insert passes from order_rows_for_insert().
            self_ref: The self-referential column definition.
            columns: Columns to insert.
            source_pk_column: Business key column in source data.
            dialect: Database dialect.
            batch_size: Rows per batch insert.
        """
        result = SelfRefInsertResult(table=self_ref.table)
        pk_col = source_pk_column or self_ref.pk_column

        # source_pk_value -> generated_db_id
        id_mapping: dict[Any, Any] = {}

        for insert_pass in passes:
            pass_rows = insert_pass.rows

            if not pass_rows:
                continue

            # Resolve FK values using accumulated ID mapping
            resolved_rows = []
            for row in pass_rows:
                resolved_row = dict(row)
                fk_val = resolved_row.get(self_ref.fk_column)

                if fk_val is not None and fk_val in id_mapping:
                    resolved_row[self_ref.fk_column] = id_mapping[fk_val]

                resolved_rows.append(resolved_row)

            # Insert in batches
            pass_inserted = 0
            for batch_start in range(0, len(resolved_rows), batch_size):
                batch = resolved_rows[batch_start : batch_start + batch_size]

                for row in batch:
                    source_pk = row.get(pk_col)
                    insert_cols = [c for c in columns if c in row]
                    col_list = ", ".join(insert_cols)
                    placeholders = ", ".join(f":{c}" for c in insert_cols)
                    params = {c: row[c] for c in insert_cols}

                    if dialect == "postgresql":
                        sql = (
                            f"INSERT INTO {self_ref.table} ({col_list}) "
                            f"VALUES ({placeholders}) "
                            f"RETURNING {self_ref.pk_column}"
                        )
                        db_result = await session.execute(text(sql), params)
                        new_id = db_result.scalar()
                    elif dialect == "mysql":
                        sql = (
                            f"INSERT INTO {self_ref.table} ({col_list}) "
                            f"VALUES ({placeholders})"
                        )
                        db_result = await session.execute(text(sql), params)
                        new_id = db_result.lastrowid
                    else:
                        raise ValueError(f"Unsupported dialect: {dialect}")

                    if source_pk is not None and new_id is not None:
                        id_mapping[source_pk] = new_id

                    pass_inserted += 1

            result.rows_per_pass.append(pass_inserted)
            result.total_rows += pass_inserted

            logger.info(
                "self_ref_pass_complete",
                table=self_ref.table,
                pass_number=insert_pass.pass_number,
                rows_inserted=pass_inserted,
                description=insert_pass.description,
            )

        result.total_passes = len(passes)
        result.id_mapping = id_mapping

        # Check for orphans (last pass with "orphan" description)
        if passes and "orphan" in passes[-1].description.lower():
            result.orphan_rows = passes[-1].rows

        logger.info(
            "self_ref_insert_complete",
            table=self_ref.table,
            total_rows=result.total_rows,
            total_passes=result.total_passes,
            orphans=len(result.orphan_rows),
        )

        return result

    # ── Depth Analysis ────────────────────────────────────────────────────

    @staticmethod
    def calculate_max_depth(
        rows: list[dict[str, Any]],
        pk_column: str,
        fk_column: str,
    ) -> int:
        """Calculate the maximum nesting depth of self-referential data."""
        pk_to_parent: dict[Any, Any] = {}
        for row in rows:
            pk = row.get(pk_column)
            fk = row.get(fk_column)
            if pk is not None:
                pk_to_parent[pk] = fk

        max_depth = 0

        for pk in pk_to_parent:
            depth = 0
            current = pk
            visited: set[Any] = set()

            while current is not None and current not in visited:
                visited.add(current)
                parent = pk_to_parent.get(current)
                if parent is None:
                    break
                depth += 1
                current = parent

            max_depth = max(max_depth, depth)

        return max_depth


# Module-level singleton
self_ref_handler = SelfRefHandler()
