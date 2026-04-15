"""Error classifier — categorize errors as transient, permanent, or user-error.

Routing logic:
    - Transient errors -> auto-retry with exponential backoff
    - Permanent errors -> alert + log, no retry
    - User errors -> return to user with actionable message
"""

from __future__ import annotations

import enum
import re
from dataclasses import dataclass
from typing import Any

import structlog

logger = structlog.get_logger(__name__)


class ErrorCategory(str, enum.Enum):
    TRANSIENT = "transient"      # Network, timeout, temp unavailability
    PERMANENT = "permanent"      # Schema mismatch, permission denied, data corruption
    USER_ERROR = "user_error"    # Invalid input, bad mapping, auth expired


class ErrorAction(str, enum.Enum):
    RETRY = "retry"
    ALERT = "alert"
    NOTIFY_USER = "notify_user"
    SKIP_ROW = "skip_row"
    ABORT_JOB = "abort_job"


@dataclass
class ClassifiedError:
    """Result of error classification."""

    original_error: str
    error_code: str
    category: ErrorCategory
    action: ErrorAction
    max_retries: int
    retry_delay_seconds: float
    user_message: str
    details: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "error_code": self.error_code,
            "category": self.category.value,
            "action": self.action.value,
            "max_retries": self.max_retries,
            "retry_delay_seconds": self.retry_delay_seconds,
            "user_message": self.user_message,
            "details": self.details,
        }


# ── Classification rules ────────────────────────────────────────────────────

# Pattern -> (category, action, max_retries, retry_delay, user_message)
_RULES: list[tuple[re.Pattern[str], ErrorCategory, ErrorAction, int, float, str]] = [
    # Transient — network / connectivity
    (re.compile(r"connection\s*(refused|reset|timed?\s*out)", re.I),
     ErrorCategory.TRANSIENT, ErrorAction.RETRY, 3, 5.0,
     "Connection issue detected. Retrying automatically."),

    (re.compile(r"(timeout|timed?\s*out|deadline\s*exceeded)", re.I),
     ErrorCategory.TRANSIENT, ErrorAction.RETRY, 3, 10.0,
     "Operation timed out. Retrying with extended timeout."),

    (re.compile(r"(502|503|504)\s*(bad\s*gateway|service\s*unavailable|gateway\s*timeout)", re.I),
     ErrorCategory.TRANSIENT, ErrorAction.RETRY, 3, 15.0,
     "Service temporarily unavailable. Retrying shortly."),

    (re.compile(r"too\s*many\s*requests|rate\s*limit", re.I),
     ErrorCategory.TRANSIENT, ErrorAction.RETRY, 5, 30.0,
     "Rate limit reached. Will retry after cooldown."),

    (re.compile(r"deadlock|lock\s*wait\s*timeout", re.I),
     ErrorCategory.TRANSIENT, ErrorAction.RETRY, 3, 2.0,
     "Database lock conflict. Retrying."),

    (re.compile(r"temporary\s*failure|transient", re.I),
     ErrorCategory.TRANSIENT, ErrorAction.RETRY, 3, 5.0,
     "Temporary failure. Retrying automatically."),

    # Permanent — data / schema
    (re.compile(r"(column|table|relation)\s*.*\s*(not\s*found|does\s*not\s*exist)", re.I),
     ErrorCategory.PERMANENT, ErrorAction.ALERT, 0, 0.0,
     "Schema mismatch: target column or table not found. Check your mapping."),

    (re.compile(r"permission\s*denied|access\s*denied|unauthorized|403", re.I),
     ErrorCategory.PERMANENT, ErrorAction.ALERT, 0, 0.0,
     "Permission denied. Check database credentials and access grants."),

    (re.compile(r"unique\s*(constraint|violation)|duplicate\s*(key|entry)", re.I),
     ErrorCategory.PERMANENT, ErrorAction.SKIP_ROW, 0, 0.0,
     "Duplicate key violation. Row skipped."),

    (re.compile(r"foreign\s*key\s*(constraint|violation)", re.I),
     ErrorCategory.PERMANENT, ErrorAction.SKIP_ROW, 0, 0.0,
     "Foreign key constraint violation. Referenced row missing."),

    (re.compile(r"data\s*truncat(ed|ion)|value\s*too\s*long", re.I),
     ErrorCategory.PERMANENT, ErrorAction.SKIP_ROW, 0, 0.0,
     "Data too long for target column. Check column width."),

    (re.compile(r"(syntax|parse)\s*error", re.I),
     ErrorCategory.PERMANENT, ErrorAction.ABORT_JOB, 0, 0.0,
     "SQL syntax error. Review generated queries."),

    # User errors — input / config
    (re.compile(r"(invalid|malformed)\s*(json|csv|xml|input|format)", re.I),
     ErrorCategory.USER_ERROR, ErrorAction.NOTIFY_USER, 0, 0.0,
     "Invalid input format. Please check your source data."),

    (re.compile(r"(missing|required)\s*(field|column|parameter|value)", re.I),
     ErrorCategory.USER_ERROR, ErrorAction.NOTIFY_USER, 0, 0.0,
     "Required field missing. Update your mapping configuration."),

    (re.compile(r"(auth|token|credential)\s*(expired|invalid|missing)", re.I),
     ErrorCategory.USER_ERROR, ErrorAction.NOTIFY_USER, 0, 0.0,
     "Authentication expired. Please reconnect your data source."),

    (re.compile(r"(type|cast)\s*(error|mismatch)|cannot\s*cast", re.I),
     ErrorCategory.USER_ERROR, ErrorAction.SKIP_ROW, 0, 0.0,
     "Data type mismatch. Add a type transformation."),

    (re.compile(r"(file|sheet|worksheet)\s*not\s*found", re.I),
     ErrorCategory.USER_ERROR, ErrorAction.NOTIFY_USER, 0, 0.0,
     "Source file or sheet not found. Verify the source path."),
]


def classify_error(
    error_message: str,
    *,
    error_code: str = "UNKNOWN",
    context: dict[str, Any] | None = None,
) -> ClassifiedError:
    """Classify an error message and determine the appropriate action.

    Args:
        error_message: The raw error string.
        error_code: Optional error code from the source system.
        context: Additional context (e.g., column name, row number).

    Returns:
        ClassifiedError with category, action, and retry config.
    """
    for pattern, category, action, retries, delay, user_msg in _RULES:
        if pattern.search(error_message):
            classified = ClassifiedError(
                original_error=error_message,
                error_code=error_code,
                category=category,
                action=action,
                max_retries=retries,
                retry_delay_seconds=delay,
                user_message=user_msg,
                details=context or {},
            )
            logger.info(
                "error_classified",
                category=category.value,
                action=action.value,
                error_code=error_code,
            )
            return classified

    # Default: treat as permanent if we can't classify
    logger.warning("error_unclassified", error_message=error_message[:200])
    return ClassifiedError(
        original_error=error_message,
        error_code=error_code,
        category=ErrorCategory.PERMANENT,
        action=ErrorAction.ALERT,
        max_retries=0,
        retry_delay_seconds=0.0,
        user_message="An unexpected error occurred. The team has been notified.",
        details=context or {},
    )


def should_retry(classified: ClassifiedError, current_attempt: int) -> bool:
    """Check if the error should be retried based on classification and attempt count."""
    return (
        classified.category == ErrorCategory.TRANSIENT
        and classified.action == ErrorAction.RETRY
        and current_attempt < classified.max_retries
    )


def get_retry_delay(classified: ClassifiedError, current_attempt: int) -> float:
    """Calculate retry delay with exponential backoff."""
    return classified.retry_delay_seconds * (2 ** current_attempt)
