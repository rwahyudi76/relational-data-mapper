"""Many-to-Many Junction Table Handler.

Detects junction/bridge tables, auto-creates junction records from flat
denormalized data, and maps source rows to both sides of M:N relationships.

Error codes: RDM-3240..RDM-3259
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import text

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from src.services.relationship_handler import ForeignKeyRelation

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class JunctionTableDef:
    """Definition of a many-to-many junction table."""

    table: str
    left_fk_column: str
    left_table: str
    left_pk_column: str
    right_fk_column: str
    right_table: str
    right_pk_column: str
    extra_columns: tuple[str, ...] = ()

    @property
    def fk_columns(self) -> tuple[str, str]:
        return (self.left_fk_column, self.right_fk_column)


@dataclass
class JunctionRecord:
    """A single junction/bridge record to insert."""

    left_fk_value: Any
    right_fk_value: Any
    extra_values: dict[str, Any] = field(default_factory=dict)


@dataclass
class JunctionResult:
    """Result of junction record creation."""

    table: str
    records_created: int = 0
    records_skipped: int = 0
    duplicates_found: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "table": self.table,
            "records_created": self.records_created,
            "records_skipped": self.records_skipped,
            "duplicates_found": self.duplicates_found,
        }


class JunctionHandler:
    """Detect and manage many-to-many junction tables."""

    # ── Detection ─────────────────────────────────────────────────────────

    @staticmethod
    def detect_junction_tables(
        schema: dict[str, Any],
        relations: list[ForeignKeyRelation],
    ) -> list[JunctionTableDef]:
        """Detect junction/bridge tables from schema.

        A junction table typically has:
        - Exactly 2 FK columns (or 2+ with the rest being extra data)
        - Few or no non-FK columns (besides PKs and timestamps)
        - A composite unique constraint on both FK columns
        """
        tables = schema.get("tables", {})
        junction_tables: list[JunctionTableDef] = []

        # Group FKs by source table
        fks_by_table: dict[str, list[ForeignKeyRelation]] = {}
        for rel in relations:
            fks_by_table.setdefault(rel.source_table, []).append(rel)

        for table_name, table_fks in fks_by_table.items():
            if len(table_fks) < 2:
                continue

            table_def = tables.get(table_name, {})
            columns = table_def.get("columns", {})
            len(columns)

            # Non-FK, non-PK, non-timestamp columns
            fk_col_names = {fk.source_column for fk in table_fks}
            meta_cols = {"id", "pk", "created_at", "updated_at", "deleted_at"}
            data_cols = {
                c for c in columns
                if c not in fk_col_names and c not in meta_cols
            }

            # Heuristic: junction table has mostly FK columns
            if len(table_fks) >= 2 and len(data_cols) <= 3:
                # Use first two FKs as the M:N relationship
                left_fk = table_fks[0]
                right_fk = table_fks[1]

                extra = tuple(data_cols)

                junction = JunctionTableDef(
                    table=table_name,
                    left_fk_column=left_fk.source_column,
                    left_table=left_fk.target_table,
                    left_pk_column=left_fk.target_column,
                    right_fk_column=right_fk.source_column,
                    right_table=right_fk.target_table,
                    right_pk_column=right_fk.target_column,
                    extra_columns=extra,
                )
                junction_tables.append(junction)

        if junction_tables:
            logger.info(
                "junction_tables_detected",
                count=len(junction_tables),
                tables=[jt.table for jt in junction_tables],
            )

        return junction_tables

    # ── Record Extraction from Flat Data ──────────────────────────────────

    @staticmethod
    def extract_junction_records(
        flat_rows: list[dict[str, Any]],
        junction_def: JunctionTableDef,
        *,
        left_source_column: str,
        right_source_column: str,
        left_lookup: dict[Any, Any] | None = None,
        right_lookup: dict[Any, Any] | None = None,
        extra_column_mapping: dict[str, str] | None = None,
        deduplicate: bool = True,
    ) -> list[JunctionRecord]:
        """Extract junction records from flat/denormalized source data.

        Given flat rows like:
            {"student_name": "Alice", "course_name": "Math", "grade": "A"}
        Creates junction records mapping student_id -> course_id.

        Args:
            flat_rows: Denormalized source rows.
            junction_def: Junction table definition.
            left_source_column: Source column for left side values.
            right_source_column: Source column for right side values.
            left_lookup: Optional map from source values to left FK IDs.
            right_lookup: Optional map from source values to right FK IDs.
            extra_column_mapping: Map from junction extra columns to source
                columns.
            deduplicate: If True, skip duplicate (left, right) pairs.
        """
        records: list[JunctionRecord] = []
        seen: set[tuple[Any, Any]] = set()

        for row in flat_rows:
            left_val = row.get(left_source_column)
            right_val = row.get(right_source_column)

            if left_val is None or right_val is None:
                continue

            # Resolve to FK IDs if lookups provided
            left_fk = left_lookup.get(left_val, left_val) if left_lookup else left_val
            right_fk = right_lookup.get(right_val, right_val) if right_lookup else right_val

            # Dedup
            pair = (left_fk, right_fk)
            if deduplicate and pair in seen:
                continue
            seen.add(pair)

            # Extra columns
            extras: dict[str, Any] = {}
            if extra_column_mapping:
                for junction_col, source_col in extra_column_mapping.items():
                    extras[junction_col] = row.get(source_col)

            records.append(JunctionRecord(
                left_fk_value=left_fk,
                right_fk_value=right_fk,
                extra_values=extras,
            ))

        logger.info(
            "junction_records_extracted",
            table=junction_def.table,
            total_source_rows=len(flat_rows),
            junction_records=len(records),
        )
        return records

    # ── Insert Junction Records ───────────────────────────────────────────

    async def insert_junction_records(
        self,
        session: AsyncSession,
        junction_def: JunctionTableDef,
        records: list[JunctionRecord],
        *,
        dialect: str = "postgresql",
        batch_size: int = 500,
        skip_duplicates: bool = True,
    ) -> JunctionResult:
        """Insert junction records into the bridge table.

        Uses ON CONFLICT / INSERT IGNORE to skip existing pairs.
        """
        result = JunctionResult(table=junction_def.table)

        if not records:
            return result

        # Build column list
        columns = [junction_def.left_fk_column, junction_def.right_fk_column]
        columns.extend(junction_def.extra_columns)

        col_list = ", ".join(columns)
        placeholders = ", ".join(f":{c}" for c in columns)

        # Build SQL
        if dialect == "postgresql":
            conflict_cols = f"{junction_def.left_fk_column}, {junction_def.right_fk_column}"
            if skip_duplicates:
                sql = (
                    f"INSERT INTO {junction_def.table} ({col_list}) "
                    f"VALUES ({placeholders}) "
                    f"ON CONFLICT ({conflict_cols}) DO NOTHING"
                )
            else:
                sql = (
                    f"INSERT INTO {junction_def.table} ({col_list}) "
                    f"VALUES ({placeholders})"
                )
        elif dialect == "mysql":
            if skip_duplicates:
                sql = (
                    f"INSERT IGNORE INTO {junction_def.table} ({col_list}) "
                    f"VALUES ({placeholders})"
                )
            else:
                sql = (
                    f"INSERT INTO {junction_def.table} ({col_list}) "
                    f"VALUES ({placeholders})"
                )
        else:
            raise ValueError(f"Unsupported dialect: {dialect}")

        # Batch insert
        for batch_start in range(0, len(records), batch_size):
            batch = records[batch_start : batch_start + batch_size]

            for record in batch:
                params: dict[str, Any] = {
                    junction_def.left_fk_column: record.left_fk_value,
                    junction_def.right_fk_column: record.right_fk_value,
                }
                params.update(record.extra_values)

                try:
                    db_result = await session.execute(text(sql), params)
                    if db_result.rowcount and db_result.rowcount > 0:
                        result.records_created += 1
                    else:
                        result.records_skipped += 1
                        result.duplicates_found += 1
                except Exception as exc:
                    logger.warning(
                        "junction_insert_error",
                        table=junction_def.table,
                        error=str(exc),
                        left=record.left_fk_value,
                        right=record.right_fk_value,
                    )
                    result.records_skipped += 1

        logger.info(
            "junction_records_inserted",
            table=junction_def.table,
            created=result.records_created,
            skipped=result.records_skipped,
            duplicates=result.duplicates_found,
        )

        return result


# Module-level singleton
junction_handler = JunctionHandler()
