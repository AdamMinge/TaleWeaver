"""The health check: server version, protocol version and database reachability."""

from fastapi import APIRouter, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncEngine
from taleweaver_protocol import PROTOCOL_VERSION, HealthResponse

from taleweaver_server import __version__
from taleweaver_server.adapters.db.engine import database_ok

router = APIRouter()


@router.get("/health")
async def health(request: Request, response: Response) -> HealthResponse:
    engine: AsyncEngine = request.app.state.engine
    up = await database_ok(engine)
    if not up:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthResponse(
        status="ok" if up else "degraded",
        server_version=__version__,
        protocol_version=PROTOCOL_VERSION,
        database="ok" if up else "unavailable",
    )
