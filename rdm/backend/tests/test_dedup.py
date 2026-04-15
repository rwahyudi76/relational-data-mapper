"""Unit tests for deduplication engine.

Tests all dedup strategies, unique key detection, conflict resolution,
and SQL clause generation for ON CONFLICT / ON DUPLICATE KEY.
"""

from __future__ import annotations

import pytest

from src.services.dedup_engine import DedupEngine, DedupStrategy, UniqueKeyDef


class TestDedupStrategyDetection:
    """Tests for dedup strategy parsing and validation."""

    def test_parse_insert_skip(self):
        assert DedupStrategy.INSERT_SKIP == DedupStrategy("insert_skip")

    def test_parse_upsert(self):
        assert DedupStrategy.UPSERT == DedupStrategy("upsert")

    def test_parse_insert_update(self):
        assert DedupStrategy.INSERT_UPDATE == DedupStrategy("insert_update")

    def test_parse_keep_newest(self):
        assert DedupStrategy.KEEP_NEWEST == DedupStrategy("keep_newest")

    def test_parse_keep_oldest(self):
        assert DedupStrategy.KEEP_OLDEST == DedupStrategy("keep_oldest")

    def test_invalid_strategy_raises(self):
        with pytest.raises(ValueError):
            DedupStrategy("invalid_strategy")


class TestUniqueKeyDef:
    """Tests for unique key definitions."""

    def test_single_column_key(self):
        key = UniqueKeyDef(table="users", columns=("email",))
        assert not key.is_composite

    def test_composite_key(self):
        key = UniqueKeyDef(table="enrollments", columns=("student_id", "course_id"))
        assert key.is_composite

    def test_key_name_optional(self):
        key = UniqueKeyDef(table="users", columns=("email",))
        assert key.name is None

    def test_key_with_name(self):
        key = UniqueKeyDef(table="users", columns=("email",), name="uq_users_email")
        assert key.name == "uq_users_email"


class TestDuplicateDetection:
    """Tests for in-memory duplicate detection."""

    def test_detect_duplicates_single_column(self):
        """Should detect rows with duplicate values in the unique column."""
        engine = DedupEngine(
            strategy=DedupStrategy.INSERT_SKIP,
            unique_keys=[UniqueKeyDef(table="users", columns=("email",))],
        )
        rows = [
            {"email": "alice@example.com", "name": "Alice"},
            {"email": "bob@example.com", "name": "Bob"},
            {"email": "alice@example.com", "name": "Alice Duplicate"},
        ]
        unique, duplicates = engine.detect_duplicates(rows)
        assert len(unique) == 2
        assert len(duplicates) == 1
        assert duplicates[0]["name"] == "Alice Duplicate"

    def test_detect_duplicates_composite_key(self):
        """Should detect duplicates using composite key columns."""
        engine = DedupEngine(
            strategy=DedupStrategy.INSERT_SKIP,
            unique_keys=[UniqueKeyDef(table="grades", columns=("student_id", "course_id"))],
        )
        rows = [
            {"student_id": 1, "course_id": "CS101", "grade": "A"},
            {"student_id": 1, "course_id": "CS102", "grade": "B"},
            {"student_id": 1, "course_id": "CS101", "grade": "A+"},  # duplicate
        ]
        unique, duplicates = engine.detect_duplicates(rows)
        assert len(unique) == 2
        assert len(duplicates) == 1

    def test_no_duplicates(self):
        """All unique rows should pass through."""
        engine = DedupEngine(
            strategy=DedupStrategy.INSERT_SKIP,
            unique_keys=[UniqueKeyDef(table="users", columns=("id",))],
        )
        rows = [{"id": 1}, {"id": 2}, {"id": 3}]
        unique, duplicates = engine.detect_duplicates(rows)
        assert len(unique) == 3
        assert len(duplicates) == 0

    def test_all_duplicates(self):
        """All rows duplicated should keep only first occurrence."""
        engine = DedupEngine(
            strategy=DedupStrategy.INSERT_SKIP,
            unique_keys=[UniqueKeyDef(table="users", columns=("email",))],
        )
        rows = [
            {"email": "same@example.com", "idx": 1},
            {"email": "same@example.com", "idx": 2},
            {"email": "same@example.com", "idx": 3},
        ]
        unique, duplicates = engine.detect_duplicates(rows)
        assert len(unique) == 1
        assert len(duplicates) == 2


class TestConflictResolution:
    """Tests for conflict resolution strategies."""

    def test_keep_newest_strategy(self):
        """KEEP_NEWEST should keep the row with the latest timestamp."""
        engine = DedupEngine(
            strategy=DedupStrategy.KEEP_NEWEST,
            unique_keys=[UniqueKeyDef(table="users", columns=("email",))],
            timestamp_column="updated_at",
        )
        rows = [
            {"email": "alice@example.com", "name": "Old", "updated_at": "2025-01-01"},
            {"email": "alice@example.com", "name": "New", "updated_at": "2025-06-15"},
        ]
        unique, _ = engine.detect_duplicates(rows)
        assert len(unique) == 1
        assert unique[0]["name"] == "New"

    def test_keep_oldest_strategy(self):
        """KEEP_OLDEST should keep the row with the earliest timestamp."""
        engine = DedupEngine(
            strategy=DedupStrategy.KEEP_OLDEST,
            unique_keys=[UniqueKeyDef(table="users", columns=("email",))],
            timestamp_column="updated_at",
        )
        rows = [
            {"email": "alice@example.com", "name": "Old", "updated_at": "2025-01-01"},
            {"email": "alice@example.com", "name": "New", "updated_at": "2025-06-15"},
        ]
        unique, _ = engine.detect_duplicates(rows)
        assert len(unique) == 1
        assert unique[0]["name"] == "Old"


class TestSQLGeneration:
    """Tests for SQL conflict clause generation."""

    def test_postgres_on_conflict_skip(self):
        """Should generate ON CONFLICT DO NOTHING for PostgreSQL."""
        engine = DedupEngine(
            strategy=DedupStrategy.INSERT_SKIP,
            unique_keys=[UniqueKeyDef(table="users", columns=("email",))],
        )
        clause = engine.generate_conflict_clause("postgresql")
        assert "ON CONFLICT" in clause
        assert "DO NOTHING" in clause

    def test_postgres_on_conflict_upsert(self):
        """Should generate ON CONFLICT DO UPDATE for PostgreSQL."""
        engine = DedupEngine(
            strategy=DedupStrategy.UPSERT,
            unique_keys=[UniqueKeyDef(table="users", columns=("email",))],
        )
        clause = engine.generate_conflict_clause("postgresql", update_columns=["name", "age"])
        assert "ON CONFLICT" in clause
        assert "DO UPDATE SET" in clause

    def test_mysql_on_duplicate_key(self):
        """Should generate ON DUPLICATE KEY UPDATE for MySQL."""
        engine = DedupEngine(
            strategy=DedupStrategy.UPSERT,
            unique_keys=[UniqueKeyDef(table="users", columns=("email",))],
        )
        clause = engine.generate_conflict_clause("mysql", update_columns=["name"])
        assert "ON DUPLICATE KEY UPDATE" in clause
