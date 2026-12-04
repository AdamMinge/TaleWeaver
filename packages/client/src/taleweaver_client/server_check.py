"""Is there a TaleWeaver server at this URL, and does it speak our protocol?"""

from dataclasses import dataclass

import httpx
from pydantic import BaseModel, ValidationError
from taleweaver_protocol import PROTOCOL_VERSION, HealthResponse, is_compatible

HEALTH_PATH = "/api/v1/health"
TIMEOUT_SECONDS = 5.0
_ANSWERING = (httpx.codes.OK, httpx.codes.SERVICE_UNAVAILABLE)  # 503 = up, database down


class _AnyHealth(BaseModel):
    """The one field every past and future health reply keeps: read it before anything else."""

    protocol_version: str


@dataclass(frozen=True)
class ServerCheck:
    ok: bool
    message: str
    url: str = ""  # where the server really answered (after redirects): the one to save


def normalize_server_url(raw: str) -> str:
    url = raw.strip()
    if "://" not in url:
        url = "https://" + url
    return url.rstrip("/")


def check_server(url: str, *, transport: httpx.BaseTransport | None = None) -> ServerCheck:
    base = normalize_server_url(url)
    try:
        with httpx.Client(
            transport=transport, timeout=TIMEOUT_SECONDS, follow_redirects=True
        ) as client:
            response = client.get(base + HEALTH_PATH)
        if response.status_code not in _ANSWERING:
            raise ValueError(f"HTTP {response.status_code}")
        server_protocol = _AnyHealth.model_validate_json(response.content).protocol_version
        if not is_compatible(PROTOCOL_VERSION, server_protocol):
            return ServerCheck(
                False,
                f"Server speaks protocol {server_protocol}, this client speaks "
                f'{PROTOCOL_VERSION}. Run "taleweaver update".',
            )
        health = HealthResponse.model_validate_json(response.content)
    except (httpx.HTTPError, httpx.InvalidURL, ValidationError, ValueError) as e:
        reason = "not a TaleWeaver health response" if isinstance(e, ValidationError) else e
        return ServerCheck(False, f"Cannot reach a TaleWeaver server at {base}: {reason}")
    answered = str(response.url).removesuffix(HEALTH_PATH).rstrip("/")
    return ServerCheck(
        True,
        f"Connected to TaleWeaver {health.server_version} "
        f"(protocol {health.protocol_version}, database {health.database}).",
        url=answered or base,
    )
