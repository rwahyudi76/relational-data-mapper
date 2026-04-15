"""Transformation Rules Engine — Phase 4.

Central orchestrator that delegates to specialized modules:
- functions:       Built-in transformation function library
- conditional:     Conditional rules (if/then/else with nested AND/OR)
- expression:      Custom expression language with sandboxed eval
- pipeline:        Chained multi-step transforms
- masking:         PII/data masking (email, phone, hash, redact)
- lookup:          Lookup enrichment from reference tables
- computed:        Virtual computed columns
- validation:      Row-level validation rules
- datetime_suite:  Timezone, business days, locale-aware dates
- unit_converter:  Currency, metric/imperial, temperature
- geocoding:       Address normalization, coordinate extraction
- custom_script:   Sandboxed Python script execution
"""

from __future__ import annotations

from typing import Any

import structlog

from src.errors import TransformationError

logger = structlog.get_logger(__name__)


class TransformEngine:
    """Top-level orchestrator for all transformation operations.

    Usage:
        engine = TransformEngine()

        # Apply a single function
        result = engine.apply_function("upper", "hello")

        # Evaluate an expression
        result = engine.evaluate_expression("row.price * row.qty", row={...})

        # Run a full pipeline
        result = engine.run_pipeline(pipeline_config, row={...})

        # Apply any transform config (auto-detects type)
        result = engine.apply_transform(config, row={...})
    """

    def __init__(self) -> None:
        # Lazy-loaded singletons
        self._function_registry = None

    @property
    def function_registry(self) -> Any:
        if self._function_registry is None:
            from src.services.transformations.functions import FunctionRegistry
            self._function_registry = FunctionRegistry.get()
        return self._function_registry

    # ------------------------------------------------------------------
    # Built-in functions
    # ------------------------------------------------------------------

    def apply_function(self, name: str, value: Any, **kwargs: Any) -> Any:
        """Apply a single built-in function."""
        fn = self.function_registry.lookup(name)
        return fn.execute(value, **kwargs)

    def list_functions(self, category: str | None = None) -> list[dict[str, Any]]:
        """List available functions, optionally filtered by category."""
        if category:
            from src.services.transformations.functions import FunctionCategory
            cat = FunctionCategory(category)
            return [f.to_dict() for f in self.function_registry.list_by_category(cat)]
        return self.function_registry.to_dict_list()

    # ------------------------------------------------------------------
    # Expressions
    # ------------------------------------------------------------------

    def evaluate_expression(
        self,
        expression: str,
        row: dict[str, Any] | None = None,
        index: int = 0,
        total_rows: int = 0,
    ) -> Any:
        """Evaluate a custom expression."""
        from src.services.transformations.expression import evaluate_expression
        return evaluate_expression(expression, row=row, index=index, total_rows=total_rows)

    def validate_expression(self, expression: str) -> dict[str, Any]:
        """Validate expression syntax."""
        from src.services.transformations.expression import validate_expression
        return validate_expression(expression)

    # ------------------------------------------------------------------
    # Conditional rules
    # ------------------------------------------------------------------

    def evaluate_conditional(self, rule_config: dict[str, Any], row: dict[str, Any]) -> Any:
        """Evaluate a conditional rule against a row."""
        from src.services.transformations.conditional import evaluate_conditional
        return evaluate_conditional(rule_config, row)

    # ------------------------------------------------------------------
    # Pipeline
    # ------------------------------------------------------------------

    def run_pipeline(
        self,
        pipeline_config: dict[str, Any],
        row: dict[str, Any],
        source_column: str = "",
        index: int = 0,
        total_rows: int = 0,
    ) -> Any:
        """Execute a transformation pipeline on a row."""
        from src.services.transformations.pipeline import TransformPipeline

        pipeline = TransformPipeline.model_validate(pipeline_config)
        if source_column:
            pipeline.source_column = source_column
        value = row.get(pipeline.source_column or source_column, None)
        result = pipeline.execute(value, row, index=index, total_rows=total_rows)
        return result.output_value

    def run_pipeline_batch(
        self,
        pipeline_config: dict[str, Any],
        rows: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Execute a pipeline on a batch of rows."""
        from src.services.transformations.pipeline import TransformPipeline

        pipeline = TransformPipeline.model_validate(pipeline_config)
        results = pipeline.execute_batch(rows)
        return [r.model_dump() for r in results]

    # ------------------------------------------------------------------
    # Data masking
    # ------------------------------------------------------------------

    def mask_value(self, value: Any, mask_type: str, **kwargs: Any) -> Any:
        """Apply data masking."""
        from src.services.transformations.masking import apply_mask
        return apply_mask(value, mask_type, **kwargs)

    # ------------------------------------------------------------------
    # Lookup enrichment
    # ------------------------------------------------------------------

    def lookup(self, key: Any, config: dict[str, Any]) -> Any:
        """Perform a lookup against a table config."""
        from src.services.transformations.lookup import LookupTable
        table = LookupTable.from_config(config)
        return table.lookup(key)

    # ------------------------------------------------------------------
    # Computed columns
    # ------------------------------------------------------------------

    def compute_columns(
        self,
        columns_config: list[dict[str, Any]],
        row: dict[str, Any],
        index: int = 0,
        total_rows: int = 0,
    ) -> dict[str, Any]:
        """Compute virtual columns for a row."""
        from src.services.transformations.computed import ComputedColumn, ComputedColumnSet

        columns = [ComputedColumn.model_validate(c) for c in columns_config]
        column_set = ComputedColumnSet(columns=columns)
        return column_set.apply_to_row(row, index=index, total_rows=total_rows)

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    def validate_batch(
        self,
        rules_config: list[dict[str, Any]],
        rows: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Validate a batch of rows against rules."""
        from src.services.transformations.validation import ValidationRuleSet, ValidationRule

        rules = [ValidationRule.model_validate(r) for r in rules_config]
        rule_set = ValidationRuleSet(rules=rules)
        result = rule_set.validate_batch(rows)
        return result.model_dump()

    # ------------------------------------------------------------------
    # DateTime suite
    # ------------------------------------------------------------------

    def convert_timezone(self, value: Any, from_tz: str, to_tz: str) -> Any:
        """Convert datetime between timezones."""
        from src.services.transformations.datetime_suite import convert_timezone
        return convert_timezone(value, from_tz=from_tz, to_tz=to_tz)

    def add_business_days(self, value: Any, days: int, holidays: list[str] | None = None) -> Any:
        """Add business days to a date."""
        from src.services.transformations.datetime_suite import add_business_days
        return add_business_days(value, days=days, holidays=holidays)

    # ------------------------------------------------------------------
    # Unit conversion
    # ------------------------------------------------------------------

    def convert_unit(self, value: Any, conversion_type: str, **kwargs: Any) -> float:
        """Perform a unit or currency conversion."""
        from src.services.transformations.unit_converter import convert_unit
        return convert_unit(value, conversion_type=conversion_type, **kwargs)

    # ------------------------------------------------------------------
    # Geocoding
    # ------------------------------------------------------------------

    def normalize_address(self, value: Any, **kwargs: Any) -> str:
        """Normalize an address string."""
        from src.services.transformations.geocoding import normalize_address
        return normalize_address(value, **kwargs)

    def extract_coordinates(self, value: Any) -> dict[str, float | None]:
        """Extract lat/lng from a string."""
        from src.services.transformations.geocoding import extract_coordinates
        return extract_coordinates(value)

    # ------------------------------------------------------------------
    # Custom script
    # ------------------------------------------------------------------

    def execute_script(
        self,
        script: str,
        value: Any = None,
        row: dict[str, Any] | None = None,
        index: int = 0,
        total_rows: int = 0,
    ) -> Any:
        """Execute a custom Python script."""
        from src.services.transformations.custom_script import execute_script
        return execute_script(script, value=value, row=row, index=index, total_rows=total_rows)

    # ------------------------------------------------------------------
    # Universal dispatcher
    # ------------------------------------------------------------------

    def apply_transform(
        self,
        transform_config: dict[str, Any],
        row: dict[str, Any],
        source_column: str = "",
        index: int = 0,
        total_rows: int = 0,
    ) -> Any:
        """Auto-detect transform type from config and apply it.

        Config detection:
        - {"steps": [...]}                     -> pipeline
        - {"step_type": "function", ...}       -> single pipeline step
        - {"condition": {...}, ...}            -> conditional
        - {"rules": [...]}                     -> conditional rule set
        - {"expression": "..."}               -> expression
        - {"function": "...", "kwargs": {...}} -> direct function call
        - {"script": "..."}                   -> custom script
        - {"mask_type": "..."}                -> masking
        - {"computed_columns": [...]}          -> computed columns
        """
        value = row.get(source_column) if source_column else None

        # Pipeline
        if "steps" in transform_config and isinstance(transform_config.get("steps"), list):
            return self.run_pipeline(
                transform_config, row,
                source_column=source_column, index=index, total_rows=total_rows,
            )

        # Single pipeline step
        if "step_type" in transform_config:
            from src.services.transformations.pipeline import PipelineStep
            step = PipelineStep.model_validate(transform_config)
            return step.execute(value, row, index, total_rows)

        # Conditional rule
        if "condition" in transform_config:
            return self.evaluate_conditional(transform_config, row)

        # Conditional rule set
        if "rules" in transform_config and isinstance(transform_config["rules"], list):
            # Check if it looks like a conditional rule set vs validation rules
            first = transform_config["rules"][0] if transform_config["rules"] else {}
            if "condition" in first:
                return self.evaluate_conditional(transform_config, row)

        # Expression
        if "expression" in transform_config and isinstance(transform_config["expression"], str):
            return self.evaluate_expression(
                transform_config["expression"],
                row=row, index=index, total_rows=total_rows,
            )

        # Direct function call
        if "function" in transform_config:
            fn_name = transform_config["function"]
            kwargs = transform_config.get("kwargs", {})
            return self.apply_function(fn_name, value, **kwargs)

        # Custom script
        if "script" in transform_config:
            return self.execute_script(
                transform_config["script"],
                value=value, row=row, index=index, total_rows=total_rows,
            )

        # Masking
        if "mask_type" in transform_config:
            mask_type = transform_config["mask_type"]
            opts = {k: v for k, v in transform_config.items() if k != "mask_type"}
            return self.mask_value(value, mask_type, **opts)

        # Computed columns
        if "computed_columns" in transform_config:
            return self.compute_columns(
                transform_config["computed_columns"], row,
                index=index, total_rows=total_rows,
            )

        raise TransformationError(
            "Cannot determine transform type from config",
            detail={"config_keys": list(transform_config.keys())},
        )


__all__ = ["TransformEngine"]
