"""Transform testing sandbox — API routes.

Endpoints:
- GET  /api/v1/transformations/functions       — List all built-in functions
- POST /api/v1/transformations/evaluate         — Evaluate an expression
- POST /api/v1/transformations/test             — Test transform config against sample rows
- POST /api/v1/transformations/validate         — Validate a batch of rows
- POST /api/v1/transformations/mask             — Apply data masking
- POST /api/v1/transformations/convert          — Unit/currency conversion
"""

from __future__ import annotations

from typing import Any

import structlog
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/transformations", tags=["transformations"])


# ---------------------------------------------------------------------------
# Request / Response schemas
# ---------------------------------------------------------------------------

class FunctionListResponse(BaseModel):
    functions: list[dict[str, Any]]
    total: int


class EvaluateRequest(BaseModel):
    expression: str
    row: dict[str, Any] = Field(default_factory=dict)
    index: int = 0
    total_rows: int = 0


class EvaluateResponse(BaseModel):
    expression: str
    result: Any = None
    error: str | None = None
    valid: bool = True


class TransformTestRequest(BaseModel):
    """Test a transform pipeline or single transform against sample rows."""
    rows: list[dict[str, Any]]
    transform: dict[str, Any]  # Pipeline or single step config
    source_column: str = ""
    target_column: str = ""


class TransformTestResponse(BaseModel):
    rows_input: int
    rows_output: int
    results: list[dict[str, Any]]
    errors: list[dict[str, Any]] = Field(default_factory=list)
    duration_ms: float = 0.0


class ValidateRequest(BaseModel):
    rows: list[dict[str, Any]]
    rules: list[dict[str, Any]]


class ValidateResponse(BaseModel):
    total_rows: int
    valid_rows: int
    warning_rows: int
    blocked_rows: int
    errors: list[dict[str, Any]] = Field(default_factory=list)
    is_clean: bool = True


class MaskRequest(BaseModel):
    value: Any
    mask_type: str
    options: dict[str, Any] = Field(default_factory=dict)


class ConvertRequest(BaseModel):
    value: Any
    conversion_type: str
    options: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("/functions", response_model=FunctionListResponse)
async def list_functions(category: str | None = None) -> FunctionListResponse:
    """List all available built-in transformation functions."""
    from src.services.transformations.functions import FunctionCategory, FunctionRegistry

    registry = FunctionRegistry.get()

    if category:
        try:
            cat = FunctionCategory(category.lower())
        except ValueError as err:
            raise HTTPException(
                status_code=400,
                detail=f"Unknown category: '{category}'. Available: {[c.value for c in FunctionCategory]}",
            ) from err
        funcs = [f.to_dict() for f in registry.list_by_category(cat)]
    else:
        funcs = registry.to_dict_list()

    return FunctionListResponse(functions=funcs, total=len(funcs))


@router.post("/evaluate", response_model=EvaluateResponse)
async def evaluate_expression_endpoint(request: EvaluateRequest) -> EvaluateResponse:
    """Evaluate a custom expression against a row."""
    from src.services.transformations.expression import evaluate_expression, validate_expression

    # Validate first
    validation = validate_expression(request.expression)
    if not validation["valid"]:
        return EvaluateResponse(
            expression=request.expression,
            valid=False,
            error="; ".join(validation["errors"]),
        )

    try:
        result = evaluate_expression(
            request.expression,
            row=request.row,
            index=request.index,
            total_rows=request.total_rows,
        )
        # Ensure result is JSON-serializable
        result = _make_serializable(result)
        return EvaluateResponse(expression=request.expression, result=result)
    except Exception as exc:
        return EvaluateResponse(
            expression=request.expression,
            valid=False,
            error=str(exc),
        )


@router.post("/test", response_model=TransformTestResponse)
async def test_transform(request: TransformTestRequest) -> TransformTestResponse:
    """Test a transformation config against sample rows.

    The `transform` field can be:
    - A pipeline config: {"steps": [...]}
    - A single function step: {"step_type": "function", "config": {"function": "upper"}}
    - A conditional rule: {"condition": {...}, "then_action": {...}}
    - An expression: {"expression": "..."}
    """
    import time

    from src.services.transformations import TransformEngine

    start = time.perf_counter()
    engine = TransformEngine()

    results: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    total = len(request.rows)

    for idx, row in enumerate(request.rows):
        try:
            transformed_value = engine.apply_transform(
                transform_config=request.transform,
                row=row,
                source_column=request.source_column,
                index=idx,
                total_rows=total,
            )
            output_row = dict(row)
            target = request.target_column or request.source_column or "_result"
            output_row[target] = _make_serializable(transformed_value)
            results.append(output_row)
        except Exception as exc:
            errors.append({
                "row_index": idx,
                "error": str(exc),
                "row_preview": {k: repr(v)[:50] for k, v in row.items()},
            })
            results.append(dict(row))

    duration_ms = (time.perf_counter() - start) * 1000

    return TransformTestResponse(
        rows_input=total,
        rows_output=len(results),
        results=results,
        errors=errors,
        duration_ms=round(duration_ms, 2),
    )


@router.post("/validate", response_model=ValidateResponse)
async def validate_batch(request: ValidateRequest) -> ValidateResponse:
    """Validate a batch of rows against validation rules."""
    from src.services.transformations.validation import ValidationRule, ValidationRuleSet

    rules = [ValidationRule.model_validate(r) for r in request.rules]
    rule_set = ValidationRuleSet(rules=rules)
    result = rule_set.validate_batch(request.rows)

    return ValidateResponse(
        total_rows=result.total_rows,
        valid_rows=result.valid_rows,
        warning_rows=result.warning_rows,
        blocked_rows=result.blocked_rows,
        errors=result.errors,
        is_clean=result.is_clean,
    )


@router.post("/mask")
async def apply_mask(request: MaskRequest) -> dict[str, Any]:
    """Apply a data masking function."""
    from src.services.transformations.masking import apply_mask as do_mask

    try:
        result = do_mask(request.value, request.mask_type, **request.options)
        return {"original": request.value, "masked": _make_serializable(result)}
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/mask/types")
async def get_mask_types() -> dict[str, Any]:
    """List available masking types."""
    from src.services.transformations.masking import list_mask_types
    return {"types": list_mask_types()}


@router.post("/convert")
async def convert_unit(request: ConvertRequest) -> dict[str, Any]:
    """Perform a unit or currency conversion."""
    from src.services.transformations.unit_converter import convert_unit as do_convert

    try:
        result = do_convert(request.value, conversion_type=request.conversion_type, **request.options)
        return {"original": request.value, "converted": result, "type": request.conversion_type}
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_serializable(value: Any) -> Any:
    """Ensure a value is JSON-serializable."""
    from datetime import date, datetime

    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return [_make_serializable(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _make_serializable(v) for k, v in value.items()}
    if isinstance(value, set):
        return [_make_serializable(v) for v in sorted(value, key=str)]
    return str(value)
