"""The one error body every REST endpoint returns."""

from pydantic import Field

from ._base import WireModel


class ErrorResponse(WireModel):
    code: str  # machine-readable: not_found, unauthorized, invalid_request, ...
    message: str  # for the player
    details: list[str] = Field(default_factory=list)
