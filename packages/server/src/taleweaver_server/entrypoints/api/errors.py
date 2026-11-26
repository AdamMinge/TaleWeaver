"""One place that turns exceptions into the API's error format and status codes."""

from collections.abc import Mapping, Sequence
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from taleweaver_engine.packs import PackError
from taleweaver_protocol import ErrorResponse

from taleweaver_server.domain.errors import (
    DomainError,
    ForbiddenError,
    NotFoundError,
    TooManyAttemptsError,
    UnauthorizedError,
)

# Most specific first: the first matching class wins.
_DOMAIN_STATUS: tuple[tuple[type[DomainError], int, str], ...] = (
    (NotFoundError, 404, "not_found"),
    (UnauthorizedError, 401, "unauthorized"),
    (ForbiddenError, 403, "forbidden"),
    (TooManyAttemptsError, 429, "too_many_attempts"),
    (DomainError, 400, "rejected"),
)


def _respond(
    status: int, code: str, message: str, details: list[str] | None = None
) -> JSONResponse:
    body = ErrorResponse(code=code, message=message, details=details or [])
    return JSONResponse(status_code=status, content=body.model_dump(mode="json"))


def _locations(errors: Sequence[Mapping[str, Any]]) -> list[str]:
    """'loc: message' per problem (no input values: they may be passwords)."""
    out = []
    for err in errors:
        loc = ".".join(str(p) for p in err.get("loc", ()))
        out.append(f"{loc}: {err.get('msg')}" if loc else str(err.get("msg")))
    return out


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def domain(_: Request, exc: DomainError) -> JSONResponse:
        status, code = next((s, c) for cls, s, c in _DOMAIN_STATUS if isinstance(exc, cls))
        return _respond(status, code, str(exc))

    @app.exception_handler(PackError)
    async def pack(_: Request, exc: PackError) -> JSONResponse:
        return _respond(422, "invalid_pack", "the pack has problems", exc.errors)

    @app.exception_handler(RequestValidationError)
    async def request_invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        return _respond(
            422, "invalid_request", "the request is invalid", _locations(list(exc.errors()))
        )

    @app.exception_handler(ValidationError)
    async def model_invalid(_: Request, exc: ValidationError) -> JSONResponse:
        errors = exc.errors(include_url=False, include_input=False)
        return _respond(422, "invalid_request", "the request is invalid", _locations(errors))
