"""Data Reconciliation Report.

After import: compares source count vs target count per table, identifies
missing rows, checks FK integrity, and generates a comprehensive report.

Error codes: RDM-3300..RDM-3319
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import text

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)


class ReconciliationStatus(StrEnum):
    """Overall reconciliation status."""

    PASS = "pass"
    WARN = "warn"
    FAIL = "fail"


@dataclass
class TableReconciliation:
    """Reconciliation result for a single table."""

    table: str
    source_count: int = 0
    target_count: int = 0
    inserted_count: int = 0
    updated_count: int = 0
    skipped_count: int = 0
    missing_count: int = 0
    extra_count: int = 0
    match_percentage: float = 0.0
    status: ReconciliationStatus = ReconciliationStatus.PASS
    missing_keys: list[Any] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "table": self.table,
            "source_count": self.source_count,
            "target_count": self.target_count,
            "inserted_count": self.inserted_count,
            "updated_count": self.updated_count,
            "skipped_count": self.skipped_count,
            "missing_count": self.missing_count,
            "extra_count": self.extra_count,
            "match_percentage": round(self.match_percentage, 2),
            "status": self.status.value,
            "missing_keys_sample": self.missing_keys[:20],
            "notes": self.notes,
        }


@dataclass
class FKIntegrityCheck:
    """Result of FK integrity check for a relationship."""

    child_table: str
    parent_table: str
    fk_column: str
    orphan_count: int = 0
    null_fk_count: int = 0
    total_child_rows: int = 0
    integrity_ok: bool = True
    orphan_values: list[Any] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "child_table": self.child_table,
            "parent_table": self.parent_table,
            "fk_column": self.fk_column,
            "orphan_count": self.orphan_count,
            "null_fk_count": self.null_fk_count,
            "total_child_rows": self.total_child_rows,
            "integrity_ok": self.integrity_ok,
            "orphan_values_sample": self.orphan_values[:20],
        }


@dataclass
class ReconciliationReport:
    """Full data reconciliation report after an import operation."""

    job_id: str | None = None
    generated_at: str = ""
    overall_status: ReconciliationStatus = ReconciliationStatus.PASS
    tables: list[TableReconciliation] = field(default_factory=list)
    fk_checks: list[FKIntegrityCheck] = field(default_factory=list)
    total_source_rows: int = 0
    total_target_rows: int = 0
    total_missing: int = 0
    duration_seconds: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "generated_at": self.generated_at,
            "overall_status": self.overall_status.value,
            "summary": {
                "total_source_rows": self.total_source_rows,
                "total_target_rows": self.total_target_rows,
                "total_missing": self.total_missing,
                "duration_seconds": round(self.duration_seconds, 3),
                "tables_checked": len(self.tables),
                "fk_checks_performed": len(self.fk_checks),
            },
            "tables": [t.to_dict() for t in self.tables],
            "fk_integrity": [f.to_dict() for f in self.fk_checks],
        }


class ReconciliationEngine:
    """Generate data reconciliation reports after ETL import."""

    # ── Table-Level Reconciliation ────────────────────────────────────────

    def reconcile_table(
        self,
        table: str,
        source_count: int,
        target_count: int,
        *,
        inserted: int = 0,
        updated: int = 0,
        skipped: int = 0,
        missing_keys: list[Any] | None = None,
    ) -> TableReconciliation:
        """Reconcile source vs target counts for a single table.

        Args:
            table: Table name.
            source_count: Number of rows in source data.
            target_count: Number of rows in target after import.
            inserted: Rows inserted during import.
            updated: Rows updated during import.
            skipped: Rows skipped (dedup, errors, etc.).
            missing_keys: PK/unique key values not found in target.
        """
        recon = TableReconciliation(
            table=table,
            source_count=source_count,
            target_count=target_count,
            inserted_count=inserted,
            updated_count=updated,
            skipped_count=skipped,
        )

        if missing_keys:
            recon.missing_keys = missing_keys
            recon.missing_count = len(missing_keys)

        # Calculate match percentage
        if source_count > 0:
            accounted = inserted + updated + skipped
            recon.match_percentage = (accounted / source_count) * 100
        else:
            recon.match_percentage = 100.0

        # Determine status
        expected_target = inserted + updated
        if target_count < expected_target:
            recon.missing_count = expected_target - target_count
            recon.status = ReconciliationStatus.FAIL
            recon.notes.append(
                f"Expected at least {expected_target} rows in target, "
                f"found {target_count}"
            )
        elif recon.missing_count > 0:
            recon.status = ReconciliationStatus.WARN
            recon.notes.append(
                f"{recon.missing_count} source rows not found in target"
            )
        elif skipped > 0:
            recon.status = ReconciliationStatus.WARN
            recon.notes.append(f"{skipped} rows were skipped")

        # Extra rows (more in target than expected)
        if target_count > source_count:
            recon.extra_count = target_count - source_count
            recon.notes.append(
                f"Target has {recon.extra_count} more rows than source "
                f"(pre-existing data)"
            )

        logger.info(
            "table_reconciled",
            table=table,
            source=source_count,
            target=target_count,
            status=recon.status.value,
        )

        return recon

    # ── FK Integrity Check ────────────────────────────────────────────────

    async def check_fk_integrity(
        self,
        session: AsyncSession,
        child_table: str,
        parent_table: str,
        fk_column: str,
        parent_pk_column: str = "id",
    ) -> FKIntegrityCheck:
        """Check FK integrity between two tables in the target database.

        Finds child rows whose FK value doesn't match any parent PK.
        """
        check = FKIntegrityCheck(
            child_table=child_table,
            parent_table=parent_table,
            fk_column=fk_column,
        )

        # Total child rows
        count_sql = f"SELECT COUNT(*) FROM {child_table}"
        result = await session.execute(text(count_sql))
        check.total_child_rows = result.scalar() or 0

        # NULL FK count
        null_sql = (
            f"SELECT COUNT(*) FROM {child_table} "
            f"WHERE {fk_column} IS NULL"
        )
        result = await session.execute(text(null_sql))
        check.null_fk_count = result.scalar() or 0

        # Orphan check
        orphan_sql = (
            f"SELECT DISTINCT {fk_column} FROM {child_table} "
            f"WHERE {fk_column} IS NOT NULL "
            f"AND {fk_column} NOT IN "
            f"(SELECT {parent_pk_column} FROM {parent_table}) "
            f"LIMIT 100"
        )
        result = await session.execute(text(orphan_sql))
        orphan_rows = result.fetchall()
        check.orphan_values = [row[0] for row in orphan_rows]
        check.orphan_count = len(check.orphan_values)
        check.integrity_ok = check.orphan_count == 0

        if not check.integrity_ok:
            logger.warning(
                "fk_integrity_violation",
                child_table=child_table,
                parent_table=parent_table,
                fk_column=fk_column,
                orphan_count=check.orphan_count,
            )

        return check

    # ── Missing Rows Analysis ─────────────────────────────────────────────

    async def find_missing_rows(
        self,
        session: AsyncSession,
        table: str,
        pk_column: str,
        expected_pks: list[Any],
        *,
        batch_size: int = 1000,
    ) -> list[Any]:
        """Find PKs that exist in expected_pks but not in the target table.

        Args:
            session: Database session.
            table: Target table.
            pk_column: PK column name.
            expected_pks: List of PKs expected to be in target.
            batch_size: Check in batches to avoid huge IN clauses.

        Returns:
            List of missing PK values.
        """
        missing: list[Any] = []

        for batch_start in range(0, len(expected_pks), batch_size):
            batch = expected_pks[batch_start : batch_start + batch_size]
            placeholders = ", ".join(f":pk_{i}" for i in range(len(batch)))
            params = {f"pk_{i}": pk for i, pk in enumerate(batch)}

            sql = (
                f"SELECT {pk_column} FROM {table} "
                f"WHERE {pk_column} IN ({placeholders})"
            )
            result = await session.execute(text(sql), params)
            found = {row[0] for row in result.fetchall()}

            for pk in batch:
                if pk not in found:
                    missing.append(pk)

        if missing:
            logger.warning(
                "missing_rows_found",
                table=table,
                missing_count=len(missing),
            )

        return missing

    # ── Full Report Generation ────────────────────────────────────────────

    def generate_report(
        self,
        table_results: list[TableReconciliation],
        fk_checks: list[FKIntegrityCheck] | None = None,
        *,
        job_id: str | None = None,
        duration_seconds: float = 0.0,
    ) -> ReconciliationReport:
        """Assemble a full reconciliation report.

        Args:
            table_results: Per-table reconciliation results.
            fk_checks: Optional FK integrity check results.
            job_id: Associated import job ID.
            duration_seconds: Time taken for reconciliation.
        """
        report = ReconciliationReport(
            job_id=job_id,
            generated_at=datetime.now(UTC).isoformat(),
            tables=table_results,
            fk_checks=fk_checks or [],
            duration_seconds=duration_seconds,
        )

        # Aggregate totals
        for t in table_results:
            report.total_source_rows += t.source_count
            report.total_target_rows += t.target_count
            report.total_missing += t.missing_count

        # Determine overall status
        statuses = [t.status for t in table_results]
        fk_statuses = [
            ReconciliationStatus.FAIL
            for fk in (fk_checks or [])
            if not fk.integrity_ok
        ]
        all_statuses = statuses + fk_statuses

        if ReconciliationStatus.FAIL in all_statuses:
            report.overall_status = ReconciliationStatus.FAIL
        elif ReconciliationStatus.WARN in all_statuses:
            report.overall_status = ReconciliationStatus.WARN
        else:
            report.overall_status = ReconciliationStatus.PASS

        logger.info(
            "reconciliation_report_generated",
            job_id=job_id,
            overall_status=report.overall_status.value,
            tables_checked=len(table_results),
            fk_checks=len(fk_checks or []),
            total_missing=report.total_missing,
        )

        return report


# Module-level singleton
reconciliation_engine = ReconciliationEngine()
