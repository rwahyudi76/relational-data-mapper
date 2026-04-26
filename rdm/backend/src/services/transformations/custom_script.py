"""Sandboxed custom Python script execution.

Uses AST-based restriction to prevent:
- Import of arbitrary modules
- File system access
- Network access
- Exec/eval
- Access to dunder attributes

Pre-installed safe modules: math, re, datetime, json, decimal
"""

from __future__ import annotations

import ast
import json
import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import structlog

from src.errors import TransformationError

logger = structlog.get_logger(__name__)

# Maximum script length (characters)
MAX_SCRIPT_LENGTH = 10_000
# Maximum execution time proxy: max AST nodes
MAX_AST_NODES = 1000
# Maximum output size
MAX_OUTPUT_SIZE = 1_000_000


# ---------------------------------------------------------------------------
# Whitelist of safe names
# ---------------------------------------------------------------------------

_SAFE_MODULES = {
    "math": math,
    "re": re,
    "json": json,
    "datetime": datetime,
    "timedelta": timedelta,
    "timezone": timezone,
    "date": date,
    "Decimal": Decimal,
}

_SAFE_BUILTINS = {
    "abs": abs,
    "all": all,
    "any": any,
    "bool": bool,
    "dict": dict,
    "enumerate": enumerate,
    "filter": filter,
    "float": float,
    "frozenset": frozenset,
    "int": int,
    "isinstance": isinstance,
    "len": len,
    "list": list,
    "map": map,
    "max": max,
    "min": min,
    "pow": pow,
    "range": range,
    "reversed": reversed,
    "round": round,
    "set": set,
    "sorted": sorted,
    "str": str,
    "sum": sum,
    "tuple": tuple,
    "zip": zip,
    "None": None,
    "True": True,
    "False": False,
}

_FORBIDDEN_NAMES = {
    "__import__", "exec", "eval", "compile", "globals", "locals",
    "dir", "vars", "getattr", "setattr", "delattr", "hasattr",
    "open", "input", "print", "exit", "quit",
    "__builtins__", "__loader__", "__spec__",
    "os", "sys", "subprocess", "shutil", "pathlib",
    "socket", "http", "urllib", "requests",
}


# ---------------------------------------------------------------------------
# Script validator
# ---------------------------------------------------------------------------

class _ScriptValidator(ast.NodeVisitor):
    """Walk the AST to reject dangerous constructs."""

    def __init__(self) -> None:
        self.errors: list[str] = []
        self.node_count = 0

    def generic_visit(self, node: ast.AST) -> None:
        self.node_count += 1
        if self.node_count > MAX_AST_NODES:
            self.errors.append(f"Script too complex (>{MAX_AST_NODES} AST nodes)")
            return
        super().generic_visit(node)

    def visit_Import(self, node: ast.Import) -> None:
        self.errors.append("Import statements are not allowed")

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        self.errors.append("Import-from statements are not allowed")

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr.startswith("__") and node.attr.endswith("__"):
            self.errors.append(f"Access to dunder attribute '{node.attr}' is not allowed")
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if node.id in _FORBIDDEN_NAMES:
            self.errors.append(f"Access to '{node.id}' is not allowed")
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        if isinstance(node.func, ast.Name) and node.func.id in _FORBIDDEN_NAMES:
            self.errors.append(f"Call to '{node.func.id}' is not allowed")
        self.generic_visit(node)


def validate_script(script: str) -> list[str]:
    """Validate a custom script for safety. Returns list of error messages."""
    errors: list[str] = []

    if not script or not script.strip():
        errors.append("Script is empty")
        return errors

    if len(script) > MAX_SCRIPT_LENGTH:
        errors.append(f"Script exceeds maximum length ({MAX_SCRIPT_LENGTH} chars)")
        return errors

    try:
        tree = ast.parse(script, mode="exec")
    except SyntaxError as e:
        errors.append(f"Syntax error at line {e.lineno}: {e.msg}")
        return errors

    validator = _ScriptValidator()
    validator.visit(tree)
    return validator.errors


# ---------------------------------------------------------------------------
# Script execution
# ---------------------------------------------------------------------------

def execute_script(
    script: str,
    *,
    value: Any = None,
    row: dict[str, Any] | None = None,
    index: int = 0,
    total_rows: int = 0,
) -> Any:
    """Execute a custom Python script in a sandboxed environment.

    The script must set a variable called `result` with the output value.

    Available in the script namespace:
    - value: the current field value
    - row: dict of current row data
    - index: current row index
    - total_rows: total number of rows
    - math, re, json, datetime, timedelta, date, Decimal
    - Standard builtins (abs, len, str, int, etc.)
    """
    # Validate first
    errors = validate_script(script)
    if errors:
        raise TransformationError(
            f"Script validation failed: {'; '.join(errors)}",
            detail={"errors": errors},
        )

    # Build restricted namespace
    namespace: dict[str, Any] = {
        **_SAFE_BUILTINS,
        **_SAFE_MODULES,
        "value": value,
        "row": dict(row) if row else {},
        "index": index,
        "total_rows": total_rows,
        "result": None,
    }

    # Compile and execute
    try:
        code = compile(script, "<custom_script>", "exec")
        exec(code, {"__builtins__": {}}, namespace)  # nosec B102  # noqa: S102 — intentionally sandboxed
    except TransformationError:
        raise
    except Exception as exc:
        raise TransformationError(
            f"Script execution error: {type(exc).__name__}: {exc}",
            detail={"script_preview": script[:200]},
        ) from exc

    result = namespace.get("result")

    # Guard output size
    if isinstance(result, (str, bytes)) and len(result) > MAX_OUTPUT_SIZE:
        raise TransformationError(
            f"Script output exceeds maximum size ({MAX_OUTPUT_SIZE})",
        )

    return result
