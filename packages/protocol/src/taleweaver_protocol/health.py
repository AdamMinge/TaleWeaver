"""GET /api/v1/health: whether the server and its database are up, and which protocol it speaks."""

from typing import Literal

from pydantic import BaseModel, ConfigDict


class HealthResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: Literal["ok", "degraded"]
    server_version: str
    protocol_version: str
    database: Literal["ok", "unavailable"]
