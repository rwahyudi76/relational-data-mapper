"""Computed (virtual) columns — create new columns from expressions.

A computed column evaluates an expression against the current row and produces
a new column value that doesn't exist in the source data.
"""

from __future__ import annotations

from typing import Any

import structlog
from pydantic import BaseModel, Field

from src.errors import TransformationError
from src.services.transformations.expression import ExpressionEvaluator

logger = structlog.get_logger(__name__)


class ComputedColumn(BaseModel):
    """Definition of a single computed column."""
    name: str
    expression: str
    output_type: str = "string"  # string, integer, float, boolean, datetime
    description: str = ""
    default_on_error: Any = None

    def evaluate(self, row: dict[str, Any], index: int = 0, total_rows: int = 0) -> Any:
        """Evaluate the expression against a row and return the computed value."""
        evaluator = ExpressionEvaluator(self.expression)
        errors = evaluator.validate()
        if errors:
            raise TransformationError(
                f"Invalid computed column expression for '{self.name}': {'; '.join(errors)}",
                detail={"column": self.name, "expression": self.expression, "errors": errors},
            )
        try:
            result = evaluator.evaluate(row=row, index=index, total_rows=total_rows)
            return self._cast(result)
        except TransformationError:
            if self.default_on_error is not None:
                return self.default_on_error
            raise

    def _cast(self, value: Any) -> Any:
        """Cast the result to the declared output type."""
        if value is None:
            return None
        try:
            if self.output_type == "string":
                return str(value)
            if self.output_type == "integer":
                return int(float(value)) if not isinstance(value, int) else value
            if self.output_type == "float":
                return float(value)
            if self.output_type == "boolean":
                return bool(value)
            if self.output_type == "datetime":
                from src.services.transformations.functions import _parse_date
                if isinstance(value, str):
                    return _parse_date(value)
                return value
            return value
        except (TypeError, ValueError) as exc:
            raise TransformationError(
                f"Cannot cast computed column '{self.name}' result to {self.output_type}",
                detail={"value": repr(value)[:200], "target_type": self.output_type},
            ) from exc


class ComputedColumnSet(BaseModel):
    """A set of computed columns applied to a mapping."""
    columns: list[ComputedColumn] = Field(default_factory=list)

    def add(self, column: ComputedColumn) -> None:
        # Prevent duplicate names
        existing = {c.name for c in self.columns}
        if column.name in existing:
            raise TransformationError(
                f"Duplicate computed column name: '{column.name}'",
            )
        self.columns.append(column)

    def remove(self, name: str) -> None:
        self.columns = [c for c in self.columns if c.name != name]

    def evaluate_all(
        self,
        row: dict[str, Any],
        index: int = 0,
        total_rows: int = 0,
    ) -> dict[str, Any]:
        """Evaluate all computed columns and return a dict of {column_name: value}.

        Computed columns are evaluated in order, and each result is added to
        the row context so later columns can reference earlier ones.
        """
        augmented_row = dict(row)
        results: dict[str, Any] = {}

        for col in self.columns:
            value = col.evaluate(augmented_row, index=index, total_rows=total_rows)
            results[col.name] = value
            augmented_row[col.name] = value  # Available to subsequent columns

        return results

    def apply_to_row(
        self,
        row: dict[str, Any],
        index: int = 0,
        total_rows: int = 0,
    ) -> dict[str, Any]:
        """Return a new row dict with computed columns merged in."""
        computed = self.evaluate_all(row, index=index, total_rows=total_rows)
        return {**row, **computed}

    def apply_to_batch(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Apply computed columns to a batch of rows."""
        total = len(rows)
        return [self.apply_to_row(row, index=i, total_rows=total) for i, row in enumerate(rows)]
