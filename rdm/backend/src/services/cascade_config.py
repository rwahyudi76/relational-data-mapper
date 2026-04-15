"""Cascade Behavior Configuration.

Configures cascade behavior for related inserts: ON DELETE CASCADE,
SET NULL, RESTRICT. Handles orphan record detection and cleanup.

Error codes: RDM-3280..RDM-3299
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

import structlog

logger = structlog.get_logger(__name__)


class CascadeAction(str, Enum):
    """What happens to child rows when a parent is deleted/updated."""

    CASCADE = "cascade"         # Delete/update children too
    SET_NULL = "set_null"       # Set FK to NULL
    SET_DEFAULT = "set_default"  # Set FK to default value
    RESTRICT = "restrict"       # Prevent parent delete if children exist
    NO_ACTION = "no_action"     # Database-level no action


class OrphanHandling(str, Enum):
    """How to handle orphan records (children without valid parents)."""

    SKIP = "skip"               # Skip orphan rows during import
    SET_NULL = "set_null"       # Set FK to NULL
    SET_DEFAULT = "set_default"  # Set FK to a default parent
    DELETE = "delete"           # Delete orphan rows
    ERROR = "error"             # Raise error on orphans


@dataclass
class CascadeRule:
    """Cascade behavior rule for a FK relationship."""

    parent_table: str
    child_table: str
    child_fk_column: str
    on_delete: CascadeAction = CascadeAction.RESTRICT
    on_update: CascadeAction = CascadeAction.CASCADE
    orphan_handling: OrphanHandling = OrphanHandling.SKIP
    default_parent_id: Any = None  # Used with SET_DEFAULT

    def to_dict(self) -> dict[str, Any]:
        return {
            "parent_table": self.parent_table,
            "child_table": self.child_table,
            "child_fk_column": self.child_fk_column,
            "on_delete": self.on_delete.value,
            "on_update": self.on_update.value,
            "orphan_handling": self.orphan_handling.value,
        }


@dataclass
class OrphanReport:
    """Report of orphan records found during analysis."""

    child_table: str
    parent_table: str
    fk_column: str
    orphan_count: int = 0
    orphan_fk_values: list[Any] = field(default_factory=list)
    action_taken: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "child_table": self.child_table,
            "parent_table": self.parent_table,
            "fk_column": self.fk_column,
            "orphan_count": self.orphan_count,
            "orphan_fk_values_sample": self.orphan_fk_values[:20],
            "action_taken": self.action_taken,
        }


class CascadeConfigManager:
    """Manage cascade behavior for FK relationships during ETL."""

    def __init__(self) -> None:
        self._rules: dict[str, CascadeRule] = {}

    # ── Rule Management ───────────────────────────────────────────────────

    def add_rule(self, rule: CascadeRule) -> None:
        """Register a cascade rule for a FK relationship."""
        key = f"{rule.child_table}.{rule.child_fk_column}"
        self._rules[key] = rule
        logger.info(
            "cascade_rule_added",
            parent=rule.parent_table,
            child=rule.child_table,
            fk_column=rule.child_fk_column,
            on_delete=rule.on_delete.value,
            on_update=rule.on_update.value,
        )

    def get_rule(
        self,
        child_table: str,
        fk_column: str,
    ) -> CascadeRule | None:
        """Get cascade rule for a specific FK."""
        key = f"{child_table}.{fk_column}"
        return self._rules.get(key)

    def get_rules_for_parent(
        self,
        parent_table: str,
    ) -> list[CascadeRule]:
        """Get all cascade rules where the given table is the parent."""
        return [
            rule for rule in self._rules.values()
            if rule.parent_table == parent_table
        ]

    def get_rules_for_child(
        self,
        child_table: str,
    ) -> list[CascadeRule]:
        """Get all cascade rules where the given table is the child."""
        return [
            rule for rule in self._rules.values()
            if rule.child_table == child_table
        ]

    # ── Orphan Detection ──────────────────────────────────────────────────

    def detect_orphans(
        self,
        child_rows: list[dict[str, Any]],
        parent_pk_values: set[Any],
        rule: CascadeRule,
    ) -> OrphanReport:
        """Detect child rows whose FK values don't match any parent PK.

        Args:
            child_rows: Rows from the child table.
            parent_pk_values: Set of valid parent PK values.
            rule: The cascade rule for this relationship.
        """
        report = OrphanReport(
            child_table=rule.child_table,
            parent_table=rule.parent_table,
            fk_column=rule.child_fk_column,
        )

        orphan_values: set[Any] = set()

        for row in child_rows:
            fk_val = row.get(rule.child_fk_column)
            if fk_val is not None and fk_val not in parent_pk_values:
                report.orphan_count += 1
                orphan_values.add(fk_val)

        report.orphan_fk_values = sorted(orphan_values, key=str)

        if report.orphan_count > 0:
            logger.warning(
                "orphan_records_detected",
                child_table=rule.child_table,
                parent_table=rule.parent_table,
                fk_column=rule.child_fk_column,
                orphan_count=report.orphan_count,
                unique_fk_values=len(orphan_values),
            )

        return report

    # ── Orphan Handling ───────────────────────────────────────────────────

    def handle_orphans(
        self,
        rows: list[dict[str, Any]],
        rule: CascadeRule,
        parent_pk_values: set[Any],
    ) -> tuple[list[dict[str, Any]], OrphanReport]:
        """Apply orphan handling strategy and return processed rows.

        Returns:
            Tuple of (processed_rows, orphan_report).
        """
        report = self.detect_orphans(rows, parent_pk_values, rule)

        if report.orphan_count == 0:
            report.action_taken = "none_needed"
            return rows, report

        result: list[dict[str, Any]] = []

        if rule.orphan_handling == OrphanHandling.SKIP:
            for row in rows:
                fk_val = row.get(rule.child_fk_column)
                if fk_val is None or fk_val in parent_pk_values:
                    result.append(row)
            report.action_taken = f"skipped {report.orphan_count} orphan rows"

        elif rule.orphan_handling == OrphanHandling.SET_NULL:
            for row in rows:
                fk_val = row.get(rule.child_fk_column)
                if fk_val is not None and fk_val not in parent_pk_values:
                    row = dict(row)  # Copy to avoid mutation
                    row[rule.child_fk_column] = None
                result.append(row)
            report.action_taken = (
                f"set {report.orphan_count} orphan FK values to NULL"
            )

        elif rule.orphan_handling == OrphanHandling.SET_DEFAULT:
            if rule.default_parent_id is None:
                raise ValueError(
                    f"SET_DEFAULT orphan handling requires default_parent_id "
                    f"for {rule.child_table}.{rule.child_fk_column}"
                )
            for row in rows:
                fk_val = row.get(rule.child_fk_column)
                if fk_val is not None and fk_val not in parent_pk_values:
                    row = dict(row)
                    row[rule.child_fk_column] = rule.default_parent_id
                result.append(row)
            report.action_taken = (
                f"set {report.orphan_count} orphan FK values to "
                f"default {rule.default_parent_id}"
            )

        elif rule.orphan_handling == OrphanHandling.DELETE:
            for row in rows:
                fk_val = row.get(rule.child_fk_column)
                if fk_val is None or fk_val in parent_pk_values:
                    result.append(row)
            report.action_taken = (
                f"removed {report.orphan_count} orphan rows"
            )

        elif rule.orphan_handling == OrphanHandling.ERROR:
            raise ValueError(
                f"Orphan records found in {rule.child_table}: "
                f"{report.orphan_count} rows reference non-existent "
                f"parents in {rule.parent_table} via {rule.child_fk_column}. "
                f"FK values: {report.orphan_fk_values[:10]}"
            )

        logger.info(
            "orphans_handled",
            child_table=rule.child_table,
            action=report.action_taken,
        )

        return result, report

    # ── SQL Generation ────────────────────────────────────────────────────

    def build_cascade_constraint_sql(
        self,
        rule: CascadeRule,
        *,
        dialect: str = "postgresql",
    ) -> str:
        """Generate ALTER TABLE SQL to set cascade behavior on an FK.

        Useful for temporarily modifying FK constraints during bulk imports.
        """
        on_delete = self._action_to_sql(rule.on_delete)
        on_update = self._action_to_sql(rule.on_update)

        constraint_name = (
            f"fk_{rule.child_table}_{rule.child_fk_column}"
        )

        if dialect in ("postgresql", "mysql"):
            return (
                f"ALTER TABLE {rule.child_table} "
                f"DROP CONSTRAINT IF EXISTS {constraint_name}, "
                f"ADD CONSTRAINT {constraint_name} "
                f"FOREIGN KEY ({rule.child_fk_column}) "
                f"REFERENCES {rule.parent_table}(id) "
                f"ON DELETE {on_delete} ON UPDATE {on_update}"
            )

        raise ValueError(f"Unsupported dialect: {dialect}")

    def build_orphan_cleanup_sql(
        self,
        rule: CascadeRule,
    ) -> str:
        """Generate SQL to find/delete orphan records."""
        return (
            f"DELETE FROM {rule.child_table} "
            f"WHERE {rule.child_fk_column} IS NOT NULL "
            f"AND {rule.child_fk_column} NOT IN "
            f"(SELECT id FROM {rule.parent_table})"
        )

    # ── Helpers ───────────────────────────────────────────────────────────

    @staticmethod
    def _action_to_sql(action: CascadeAction) -> str:
        """Convert CascadeAction enum to SQL keyword."""
        mapping = {
            CascadeAction.CASCADE: "CASCADE",
            CascadeAction.SET_NULL: "SET NULL",
            CascadeAction.SET_DEFAULT: "SET DEFAULT",
            CascadeAction.RESTRICT: "RESTRICT",
            CascadeAction.NO_ACTION: "NO ACTION",
        }
        return mapping[action]

    def clear_rules(self) -> None:
        """Clear all registered cascade rules."""
        self._rules.clear()


# Module-level singleton
cascade_config_manager = CascadeConfigManager()
