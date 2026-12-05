"""What the user gets when a request goes wrong outside the rules: one short sentence, never
a stack trace. The services' own errors keep their messages (see ERROR_STATUS in events.py)."""
import logging

from fastapi import FastAPI, Request, status
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

PAGE_NOT_FOUND = "Page not found"
UNREADABLE = "The request could not be read."
UNEXPECTED = "Something went wrong. Please try again."

logger = logging.getLogger(__name__)


def sentence(status_code: int, message: str) -> JSONResponse:
    return JSONResponse({"detail": message}, status_code=status_code)


def unreadable(request: Request, reason: str) -> JSONResponse:
    # The body itself is never logged: it may hold a password
    logger.warning("Unreadable request on %s %s: %s", request.method, request.url.path, reason)
    return sentence(status.HTTP_400_BAD_REQUEST, UNREADABLE)


async def handle_http_error(request: Request, error: HTTPException):
    # No route matched, or the static folder has no such file. A route's own 404 keeps its message.
    if error.status_code == status.HTTP_404_NOT_FOUND and request.scope.get("route") is None:
        return sentence(status.HTTP_404_NOT_FOUND, PAGE_NOT_FOUND)
    # FastAPI raises a 400 "from" the cause when it cannot parse a body at all, such as bytes
    # that are not text. A 400 raised by our own routes has no cause and keeps its message.
    if error.status_code == status.HTTP_400_BAD_REQUEST and error.__cause__ is not None:
        return unreadable(request, f"{type(error.__cause__).__name__}: {error.__cause__}")
    return await http_exception_handler(request, error)


async def handle_validation_error(request: Request, error: RequestValidationError):
    for problem in error.errors():
        if problem["type"] == "json_invalid":
            reason = problem.get("ctx", {}).get("error", "invalid JSON")
            return unreadable(request, f"invalid JSON at position {problem['loc'][-1]}: {reason}")
    # The request was read, but a field is missing or wrong: FastAPI's usual 422
    return await request_validation_exception_handler(request, error)


async def hide_unexpected_errors(request: Request, call_next):
    # A middleware rather than an Exception handler: that one re-raises, and the error is logged twice
    try:
        return await call_next(request)
    except Exception:
        logger.exception("Unexpected error on %s %s", request.method, request.url.path)
        return sentence(status.HTTP_500_INTERNAL_SERVER_ERROR, UNEXPECTED)


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(HTTPException, handle_http_error)
    app.add_exception_handler(RequestValidationError, handle_validation_error)
    app.middleware("http")(hide_unexpected_errors)
