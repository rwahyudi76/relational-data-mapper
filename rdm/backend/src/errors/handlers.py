"""Global error handlers registered on the FastAPI app."""

from __future__ import annotations

from typing import TYPE_CHECKING

import structlog
from fastapi.exceptions import RequestValidationError
from fastapi.responses import ORJSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from src.errors.base import RDMError

if TYPE_CHECKING:
    from fastapi import FastAPI, Request

logger = structlog.get_logger(__name__)


async def _rdm_error_handler(_request: Request, exc: RDMError) -> ORJSONResponse:
    """Handle all RDM custom exceptions."""
    logger.warning(
        "rdm_error",
        code=exc.code,
        message=exc.message,
        detail=exc.detail,
        status=exc.status,
    )
    return ORJSONResponse(status_code=exc.status, content=exc.to_dict())


async def _http_error_handler(_request: Request, exc: StarletteHTTPException) -> ORJSONResponse:
    """Handle Starlette/FastAPI HTTP exceptions."""
    return ORJSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": f"HTTP-{exc.status_code}",
                "message": str(exc.detail),
            }
        },
    )


async def _validation_error_handler(
    _request: Request, exc: RequestValidationError
) -> ORJSONResponse:
    """Handle Pydantic validation errors with a structured response."""
    errors = []
    for err in exc.errors():
        errors.append(
            {
                "field": ".".join(str(loc) for loc in err["loc"]),
                "message": err["msg"],
                "type": err["type"],
            }
        )
    return ORJSONResponse(
        status_code=422,
        content={
            "error": {
                "code": "RDM-5001",
                "message": "Validation failed",
                "detail": {"errors": errors},
            }
        },
    )


async def _unhandled_error_handler(_request: Request, exc: Exception) -> ORJSONResponse:
    """Catch-all for unhandled exceptions. Never leak internals."""
    logger.exception("unhandled_error", error=str(exc))
    return ORJSONResponse(
        status_code=500,
        content={
            "error": {
                "code": "RDM-8001",
                "message": "Internal server error",
            }
        },
    )


def register_error_handlers(app: FastAPI) -> None:
    """Attach all error handlers to the FastAPI app."""
    app.add_exception_handler(RDMError, _rdm_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(StarletteHTTPException, _http_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(RequestValidationError, _validation_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(Exception, _unhandled_error_handler)  # type: ignore[arg-type]
