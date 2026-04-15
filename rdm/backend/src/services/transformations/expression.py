"""Custom expression language with sandboxed evaluation.

Syntax examples:
    upper(row.name) + " - " + str(row.id)
    row.price * row.quantity
    if_null(row.email, "unknown@example.com")

Built-in variables: $row (dict), $index (int), $total_rows (int)
Provides access to all registered built-in functions.
Uses AST-based sandboxing to prevent dangerous operations.
"""

from __future__ import annotations

import ast
import math
import operator as op
from typing import Any

import structlog

from src.errors import TransformationError

logger = structlog.get_logger(__name__)

# Maximum AST node count to prevent abuse
MAX_AST_NODES = 500
MAX_STRING_LENGTH = 100_000


# ---------------------------------------------------------------------------
# Safe operators
# ---------------------------------------------------------------------------

_SAFE_OPERATORS = {
    ast.Add: op.add,
    ast.Sub: op.sub,
    ast.Mult: op.mul,
    ast.Div: op.truediv,
    ast.FloorDiv: op.floordiv,
    ast.Mod: op.mod,
    ast.Pow: op.pow,
    ast.USub: op.neg,
    ast.UAdd: op.pos,
}

_SAFE_COMPARATORS = {
    ast.Eq: op.eq,
    ast.NotEq: op.ne,
    ast.Lt: op.lt,
    ast.LtE: op.le,
    ast.Gt: op.gt,
    ast.GtE: op.ge,
    ast.Is: op.is_,
    ast.IsNot: op.is_not,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
}

_SAFE_BUILTINS = {
    "abs": abs,
    "bool": bool,
    "float": float,
    "int": int,
    "len": len,
    "max": max,
    "min": min,
    "round": round,
    "str": str,
    "type": lambda x: type(x).__name__,
    "None": None,
    "True": True,
    "False": False,
    "math": math,
}


# ---------------------------------------------------------------------------
# AST Visitor — validates and evaluates
# ---------------------------------------------------------------------------

class _NodeCounter(ast.NodeVisitor):
    """Count nodes to enforce complexity limit."""

    def __init__(self) -> None:
        self.count = 0

    def generic_visit(self, node: ast.AST) -> None:
        self.count += 1
        if self.count > MAX_AST_NODES:
            raise TransformationError(
                "Expression too complex",
                detail={"max_nodes": MAX_AST_NODES},
            )
        super().generic_visit(node)


class ExpressionEvaluator:
    """AST-based expression evaluator with sandboxing."""

    def __init__(self, expression: str) -> None:
        self.expression = expression.strip()
        self._ast: ast.Expression | None = None
        self._built_in_funcs: dict[str, Any] = {}
        self._load_builtin_functions()

    def _load_builtin_functions(self) -> None:
        """Load registered transformation functions as callable helpers."""
        try:
            from src.services.transformations.functions import FunctionRegistry
            registry = FunctionRegistry.get()
            for fn in registry.list_all():
                self._built_in_funcs[fn.name] = fn.execute
        except Exception:
            pass  # Functions not yet registered

    def validate(self) -> list[str]:
        """Validate expression syntax. Returns list of error messages (empty = valid)."""
        errors: list[str] = []
        if not self.expression:
            errors.append("Expression is empty")
            return errors

        try:
            tree = ast.parse(self.expression, mode="eval")
        except SyntaxError as e:
            errors.append(f"Syntax error at position {e.offset}: {e.msg}")
            return errors

        # Check complexity
        counter = _NodeCounter()
        try:
            counter.visit(tree)
        except TransformationError as e:
            errors.append(str(e))
            return errors

        # Check for forbidden node types
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                errors.append("Import statements are not allowed")
            elif isinstance(node, ast.Attribute):
                # Allow row.field and math.func
                if isinstance(node.value, ast.Name) and node.value.id not in (
                    "row", "math", "$row"
                ):
                    errors.append(f"Attribute access on '{node.value.id}' is not allowed")

        self._ast = tree
        return errors

    def evaluate(
        self,
        row: dict[str, Any] | None = None,
        index: int = 0,
        total_rows: int = 0,
    ) -> Any:
        """Evaluate the expression against the given context."""
        if self._ast is None:
            errors = self.validate()
            if errors:
                raise TransformationError(
                    f"Invalid expression: {'; '.join(errors)}",
                    detail={"expression": self.expression, "errors": errors},
                )

        row = row or {}

        # Build the evaluation namespace
        namespace: dict[str, Any] = {
            **_SAFE_BUILTINS,
            **self._built_in_funcs,
            "row": _RowAccessor(row),
            "$row": _RowAccessor(row),
            "$index": index,
            "$total_rows": total_rows,
        }

        try:
            return self._eval_node(self._ast.body, namespace)  # type: ignore[union-attr]
        except TransformationError:
            raise
        except Exception as exc:
            raise TransformationError(
                f"Expression evaluation failed: {exc}",
                detail={"expression": self.expression},
            ) from exc

    def _eval_node(self, node: ast.AST, ns: dict[str, Any]) -> Any:
        """Recursively evaluate an AST node."""
        if isinstance(node, ast.Expression):
            return self._eval_node(node.body, ns)

        if isinstance(node, ast.Constant):
            return node.value

        if isinstance(node, ast.Name):
            if node.id in ns:
                return ns[node.id]
            raise TransformationError(f"Undefined variable: '{node.id}'")

        if isinstance(node, ast.Attribute):
            obj = self._eval_node(node.value, ns)
            if isinstance(obj, _RowAccessor):
                return obj[node.attr]
            if isinstance(obj, dict):
                return obj.get(node.attr)
            if hasattr(obj, node.attr):
                return getattr(obj, node.attr)
            raise TransformationError(f"Cannot access attribute '{node.attr}'")

        if isinstance(node, ast.Subscript):
            obj = self._eval_node(node.value, ns)
            key = self._eval_node(node.slice, ns)
            try:
                return obj[key]
            except (KeyError, IndexError, TypeError) as exc:
                raise TransformationError(f"Subscript error: {exc}")

        if isinstance(node, ast.BinOp):
            left = self._eval_node(node.left, ns)
            right = self._eval_node(node.right, ns)
            op_fn = _SAFE_OPERATORS.get(type(node.op))
            if op_fn is None:
                raise TransformationError(f"Unsupported operator: {type(node.op).__name__}")
            result = op_fn(left, right)
            if isinstance(result, str) and len(result) > MAX_STRING_LENGTH:
                raise TransformationError("Result string too long")
            return result

        if isinstance(node, ast.UnaryOp):
            operand = self._eval_node(node.operand, ns)
            op_fn = _SAFE_OPERATORS.get(type(node.op))
            if op_fn is None:
                raise TransformationError(f"Unsupported unary operator: {type(node.op).__name__}")
            return op_fn(operand)

        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                result = True
                for val_node in node.values:
                    result = self._eval_node(val_node, ns)
                    if not result:
                        return result
                return result
            if isinstance(node.op, ast.Or):
                result = False
                for val_node in node.values:
                    result = self._eval_node(val_node, ns)
                    if result:
                        return result
                return result

        if isinstance(node, ast.Compare):
            left = self._eval_node(node.left, ns)
            for comparator_op, comparator_node in zip(node.ops, node.comparators):
                right = self._eval_node(comparator_node, ns)
                cmp_fn = _SAFE_COMPARATORS.get(type(comparator_op))
                if cmp_fn is None:
                    raise TransformationError(
                        f"Unsupported comparator: {type(comparator_op).__name__}"
                    )
                if not cmp_fn(left, right):
                    return False
                left = right
            return True

        if isinstance(node, ast.IfExp):
            test = self._eval_node(node.test, ns)
            if test:
                return self._eval_node(node.body, ns)
            return self._eval_node(node.orelse, ns)

        if isinstance(node, ast.Call):
            func = self._eval_node(node.func, ns)
            if not callable(func):
                raise TransformationError(f"'{func}' is not callable")
            args = [self._eval_node(a, ns) for a in node.args]
            kwargs = {kw.arg: self._eval_node(kw.value, ns) for kw in node.keywords if kw.arg}
            return func(*args, **kwargs)

        if isinstance(node, ast.List):
            return [self._eval_node(e, ns) for e in node.elts]

        if isinstance(node, ast.Tuple):
            return tuple(self._eval_node(e, ns) for e in node.elts)

        if isinstance(node, ast.Dict):
            keys = [self._eval_node(k, ns) if k else None for k in node.keys]
            values = [self._eval_node(v, ns) for v in node.values]
            return dict(zip(keys, values))

        if isinstance(node, ast.JoinedStr):
            # f-string support
            parts = []
            for val in node.values:
                if isinstance(val, ast.Constant):
                    parts.append(str(val.value))
                elif isinstance(val, ast.FormattedValue):
                    parts.append(str(self._eval_node(val.value, ns)))
                else:
                    parts.append(str(self._eval_node(val, ns)))
            return "".join(parts)

        raise TransformationError(
            f"Unsupported expression element: {type(node).__name__}",
            detail={"expression": self.expression},
        )


class _RowAccessor:
    """Dict wrapper that supports attribute-style access (row.field_name)."""

    __slots__ = ("_data",)

    def __init__(self, data: dict[str, Any]) -> None:
        self._data = data

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        return self._data.get(name)

    def __getitem__(self, key: str) -> Any:
        return self._data.get(key)

    def __contains__(self, key: str) -> bool:
        return key in self._data

    def __repr__(self) -> str:
        return f"RowAccessor({self._data})"

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def keys(self) -> Any:
        return self._data.keys()


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def validate_expression(expression: str) -> dict[str, Any]:
    """Validate expression syntax and return result."""
    evaluator = ExpressionEvaluator(expression)
    errors = evaluator.validate()
    return {
        "expression": expression,
        "valid": len(errors) == 0,
        "errors": errors,
    }


def evaluate_expression(
    expression: str,
    row: dict[str, Any] | None = None,
    index: int = 0,
    total_rows: int = 0,
) -> Any:
    """Evaluate an expression and return the result."""
    evaluator = ExpressionEvaluator(expression)
    return evaluator.evaluate(row=row, index=index, total_rows=total_rows)
