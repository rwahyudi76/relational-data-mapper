"""Conditional transformation rules engine.

Supports:
- Single conditions: field + operator + value
- Nested AND/OR groups
- Then/Else branches that produce a transformed value
- JSON-serializable rule definitions
"""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Any

import structlog
from pydantic import BaseModel, Field

from src.errors import TransformationError

logger = structlog.get_logger(__name__)


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------

class Operator(StrEnum):
    EQ = "eq"
    NEQ = "neq"
    CONTAINS = "contains"
    STARTS_WITH = "starts_with"
    ENDS_WITH = "ends_with"
    REGEX = "regex"
    GT = "gt"
    LT = "lt"
    GTE = "gte"
    LTE = "lte"
    IS_NULL = "is_null"
    NOT_NULL = "not_null"
    IN_LIST = "in_list"


def _coerce_numeric(a: Any, b: Any) -> tuple[float, float]:
    """Attempt to coerce both values to float for numeric comparison."""
    try:
        return float(a), float(b)
    except (TypeError, ValueError) as err:
        raise TransformationError(
            f"Cannot compare '{a}' and '{b}' numerically",
            detail={"a": repr(a), "b": repr(b)},
        ) from err


def evaluate_operator(field_value: Any, operator: Operator, condition_value: Any = None) -> bool:
    """Evaluate a single condition operator against a field value."""
    if operator == Operator.IS_NULL:
        return field_value is None
    if operator == Operator.NOT_NULL:
        return field_value is not None
    if operator == Operator.EQ:
        return field_value == condition_value
    if operator == Operator.NEQ:
        return field_value != condition_value
    if operator == Operator.CONTAINS:
        return str(condition_value) in str(field_value)
    if operator == Operator.STARTS_WITH:
        return str(field_value).startswith(str(condition_value))
    if operator == Operator.ENDS_WITH:
        return str(field_value).endswith(str(condition_value))
    if operator == Operator.REGEX:
        return bool(re.search(str(condition_value), str(field_value)))
    if operator == Operator.IN_LIST:
        if isinstance(condition_value, list):
            return field_value in condition_value
        return field_value in [v.strip() for v in str(condition_value).split(",")]
    if operator == Operator.GT:
        a, b = _coerce_numeric(field_value, condition_value)
        return a > b
    if operator == Operator.LT:
        a, b = _coerce_numeric(field_value, condition_value)
        return a < b
    if operator == Operator.GTE:
        a, b = _coerce_numeric(field_value, condition_value)
        return a >= b
    if operator == Operator.LTE:
        a, b = _coerce_numeric(field_value, condition_value)
        return a <= b

    raise TransformationError(f"Unknown operator: {operator}")


# ---------------------------------------------------------------------------
# Pydantic Models (JSON-serializable)
# ---------------------------------------------------------------------------

class Condition(BaseModel):
    """A single field-level condition."""
    field: str
    operator: Operator
    value: Any = None

    def evaluate(self, row: dict[str, Any]) -> bool:
        field_value = row.get(self.field)
        return evaluate_operator(field_value, self.operator, self.value)


class LogicalOperator(StrEnum):
    AND = "and"
    OR = "or"


class ConditionGroup(BaseModel):
    """Nested AND/OR condition group."""
    logic: LogicalOperator = LogicalOperator.AND
    conditions: list[Condition | ConditionGroup] = Field(default_factory=list)

    def evaluate(self, row: dict[str, Any]) -> bool:
        if not self.conditions:
            return True
        results = [c.evaluate(row) for c in self.conditions]
        if self.logic == LogicalOperator.AND:
            return all(results)
        return any(results)


class TransformAction(BaseModel):
    """An action to perform: either a literal value or a function call."""
    type: str = "literal"  # "literal" | "function" | "field"
    value: Any = None
    function: str | None = None
    function_kwargs: dict[str, Any] = Field(default_factory=dict)
    field: str | None = None

    def execute(self, row: dict[str, Any]) -> Any:
        if self.type == "literal":
            return self.value
        if self.type == "field":
            return row.get(self.field or "")
        if self.type == "function":
            from src.services.transformations.functions import FunctionRegistry
            registry = FunctionRegistry.get()
            fn = registry.lookup(self.function or "")
            # Determine input value
            input_val = row.get(self.field or "") if self.field else self.value
            return fn.execute(input_val, **self.function_kwargs)
        raise TransformationError(f"Unknown action type: {self.type}")


class ConditionalRule(BaseModel):
    """Complete conditional rule: if <condition> then <action> else <action>."""
    name: str = ""
    condition: Condition | ConditionGroup
    then_action: TransformAction
    else_action: TransformAction | None = None

    def evaluate(self, row: dict[str, Any]) -> Any:
        """Evaluate the conditional and return the result."""
        if self.condition.evaluate(row):
            return self.then_action.execute(row)
        if self.else_action is not None:
            return self.else_action.execute(row)
        return None


class ConditionalRuleSet(BaseModel):
    """A set of conditional rules evaluated in order (first match wins)."""
    rules: list[ConditionalRule] = Field(default_factory=list)
    default_action: TransformAction | None = None

    def evaluate(self, row: dict[str, Any]) -> Any:
        for rule in self.rules:
            if rule.condition.evaluate(row):
                return rule.then_action.execute(row)
        if self.default_action is not None:
            return self.default_action.execute(row)
        return None


# ---------------------------------------------------------------------------
# Convenience helpers
# ---------------------------------------------------------------------------

def evaluate_conditional(rule_config: dict[str, Any], row: dict[str, Any]) -> Any:
    """Evaluate a conditional rule config dict against a row.

    Accepts either a single ConditionalRule or a ConditionalRuleSet config.
    """
    if "rules" in rule_config:
        rule_set = ConditionalRuleSet.model_validate(rule_config)
        return rule_set.evaluate(row)
    rule = ConditionalRule.model_validate(rule_config)
    return rule.evaluate(row)
