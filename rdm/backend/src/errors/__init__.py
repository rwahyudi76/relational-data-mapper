"""RDM Error Taxonomy.

Error code ranges:
    RDM-1xxx  Authentication & authorization
    RDM-2xxx  Data source & connection errors
    RDM-3xxx  Mapping & transformation errors
    RDM-4xxx  Job execution errors
    RDM-5xxx  Validation errors
    RDM-6xxx  Rate limiting & throttling
    RDM-7xxx  External service errors
    RDM-8xxx  System / infrastructure errors
    RDM-9xxx  WebSocket errors
"""

from src.errors.base import (
    AuthenticationError,
    AuthorizationError,
    CachingError,
    ConflictError,
    ConnectionError,
    ExternalServiceError,
    IdempotencyConflictError,
    JobExecutionError,
    MappingError,
    NotFoundError,
    RateLimitError,
    RDMError,
    RequestTimeoutError,
    SystemError,
    TransformationError,
    ValidationError,
    WebSocketError,
)
from src.errors.handlers import register_error_handlers

__all__ = [
    "RDMError",
    "AuthenticationError",
    "AuthorizationError",
    "NotFoundError",
    "ConflictError",
    "ValidationError",
    "ConnectionError",
    "MappingError",
    "TransformationError",
    "JobExecutionError",
    "RateLimitError",
    "ExternalServiceError",
    "SystemError",
    "WebSocketError",
    "RequestTimeoutError",
    "IdempotencyConflictError",
    "CachingError",
    "register_error_handlers",
]
