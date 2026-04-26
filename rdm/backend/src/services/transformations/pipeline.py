"""Transformation pipeline — chain multiple transforms on a column.

A pipeline is an ordered list of steps, each referencing a built-in function,
conditional rule, or expression. The output of each step feeds into the next.
Type validation between steps ensures compatibility.
"""

from __future__ import annotations

import time
import uuid
from enum import StrEnum
from typing import Any

import structlog
from pydantic import BaseModel, Field

from src.errors import TransformationError

logger = structlog.get_logger(__name__)


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class StepType(StrEnum):
    FUNCTION = "function"
    CONDITIONAL = "conditional"
    EXPRESSION = "expression"
    MASKING = "masking"
    LOOKUP = "lookup"
    COMPUTED = "computed"
    VALIDATION = "validation"
    CUSTOM_SCRIPT = "custom_script"


class PipelineStep(BaseModel):
    """A single step in a transformation pipeline."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    name: str = ""
    step_type: StepType
    config: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True
    continue_on_error: bool = False
    error_value: Any = None

    def execute(self, value: Any, row: dict[str, Any], index: int = 0, total_rows: int = 0) -> Any:
        """Execute this step and return the transformed value."""
        if not self.enabled:
            return value

        try:
            if self.step_type == StepType.FUNCTION:
                return self._exec_function(value)
            if self.step_type == StepType.CONDITIONAL:
                return self._exec_conditional(row)
            if self.step_type == StepType.EXPRESSION:
                return self._exec_expression(row, index, total_rows)
            if self.step_type == StepType.MASKING:
                return self._exec_masking(value)
            if self.step_type == StepType.LOOKUP:
                return self._exec_lookup(value)
            if self.step_type == StepType.VALIDATION:
                return self._exec_validation(value, row)
            if self.step_type == StepType.CUSTOM_SCRIPT:
                return self._exec_custom_script(value, row, index, total_rows)
            raise TransformationError(f"Unknown step type: {self.step_type}")
        except TransformationError:
            if self.continue_on_error:
                logger.warning("pipeline_step_error_continued", step=self.name, step_type=self.step_type)
                return self.error_value if self.error_value is not None else value
            raise

    def _exec_function(self, value: Any) -> Any:
        from src.services.transformations.functions import FunctionRegistry
        fn_name = self.config.get("function", "")
        kwargs = self.config.get("kwargs", {})
        registry = FunctionRegistry.get()
        fn = registry.lookup(fn_name)
        return fn.execute(value, **kwargs)

    def _exec_conditional(self, row: dict[str, Any]) -> Any:
        from src.services.transformations.conditional import evaluate_conditional
        return evaluate_conditional(self.config, row)

    def _exec_expression(self, row: dict[str, Any], index: int, total_rows: int) -> Any:
        from src.services.transformations.expression import evaluate_expression
        expr = self.config.get("expression", "")
        return evaluate_expression(expr, row=row, index=index, total_rows=total_rows)

    def _exec_masking(self, value: Any) -> Any:
        from src.services.transformations.masking import apply_mask
        mask_type = self.config.get("mask_type", "redact")
        kwargs = {k: v for k, v in self.config.items() if k != "mask_type"}
        return apply_mask(value, mask_type, **kwargs)

    def _exec_lookup(self, value: Any) -> Any:
        from src.services.transformations.lookup import LookupTable
        table = LookupTable.from_config(self.config)
        return table.lookup(value)

    def _exec_validation(self, value: Any, row: dict[str, Any]) -> Any:
        from src.services.transformations.validation import validate_value
        validate_value(value, self.config, row)
        return value  # Validation doesn't transform, just raises on failure

    def _exec_custom_script(self, value: Any, row: dict[str, Any], index: int, total_rows: int) -> Any:
        from src.services.transformations.custom_script import execute_script
        script = self.config.get("script", "")
        return execute_script(script, value=value, row=row, index=index, total_rows=total_rows)


class PipelineResult(BaseModel):
    """Result of executing a pipeline on a single value."""
    success: bool = True
    input_value: Any = None
    output_value: Any = None
    steps_executed: int = 0
    errors: list[dict[str, Any]] = Field(default_factory=list)
    duration_ms: float = 0.0


class TransformPipeline(BaseModel):
    """An ordered chain of transformation steps."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str = ""
    description: str = ""
    source_column: str = ""
    target_column: str = ""
    steps: list[PipelineStep] = Field(default_factory=list)

    def add_step(self, step: PipelineStep) -> None:
        self.steps.append(step)

    def remove_step(self, step_id: str) -> None:
        self.steps = [s for s in self.steps if s.id != step_id]

    def reorder_steps(self, step_ids: list[str]) -> None:
        """Reorder steps by the given list of step IDs."""
        lookup = {s.id: s for s in self.steps}
        reordered = []
        for sid in step_ids:
            if sid in lookup:
                reordered.append(lookup[sid])
        # Append any steps not in the ordering list at the end
        seen = set(step_ids)
        for s in self.steps:
            if s.id not in seen:
                reordered.append(s)
        self.steps = reordered

    def execute(
        self,
        value: Any,
        row: dict[str, Any],
        index: int = 0,
        total_rows: int = 0,
    ) -> PipelineResult:
        """Execute the full pipeline on a single value."""
        start = time.perf_counter()
        result = PipelineResult(input_value=value)
        current = value

        for step in self.steps:
            if not step.enabled:
                continue
            try:
                current = step.execute(current, row, index, total_rows)
                result.steps_executed += 1
            except TransformationError as exc:
                result.errors.append({
                    "step_id": step.id,
                    "step_name": step.name,
                    "error": str(exc),
                    "detail": getattr(exc, "detail", {}),
                })
                if not step.continue_on_error:
                    result.success = False
                    result.output_value = current
                    result.duration_ms = (time.perf_counter() - start) * 1000
                    return result
                current = step.error_value if step.error_value is not None else current
                result.steps_executed += 1

        result.output_value = current
        result.duration_ms = (time.perf_counter() - start) * 1000
        return result

    def execute_batch(
        self,
        rows: list[dict[str, Any]],
    ) -> list[PipelineResult]:
        """Execute the pipeline on multiple rows."""
        total = len(rows)
        results: list[PipelineResult] = []
        for idx, row in enumerate(rows):
            value = row.get(self.source_column)
            result = self.execute(value, row, index=idx, total_rows=total)
            results.append(result)
        return results


class PipelineTemplate(BaseModel):
    """A reusable pipeline template that can be saved and instantiated."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    description: str = ""
    category: str = ""
    tags: list[str] = Field(default_factory=list)
    pipeline: TransformPipeline

    def instantiate(
        self,
        source_column: str,
        target_column: str,
        overrides: dict[str, Any] | None = None,
    ) -> TransformPipeline:
        """Create a new pipeline instance from this template."""
        data = self.pipeline.model_dump()
        data["id"] = str(uuid.uuid4())
        data["source_column"] = source_column
        data["target_column"] = target_column
        if overrides:
            for step in data.get("steps", []):
                step_name = step.get("name", "")
                if step_name in overrides:
                    step["config"].update(overrides[step_name])
        return TransformPipeline.model_validate(data)
