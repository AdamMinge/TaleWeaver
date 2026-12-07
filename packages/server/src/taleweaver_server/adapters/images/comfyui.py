"""ComfyUI as the image generator, over its HTTP API.

The flow: POST the workflow to /prompt, poll /history/<id> (and /queue to see where the
prompt is), then fetch the image from /view and convert it to WebP.

- Waiting in ComfyUI's queue behind other work has no time limit: the generator is busy,
  not broken (the owner may be trying styles on its own page).
- Once our prompt runs, it has `run_timeout` seconds; past that it is taken off the queue,
  interrupted, and the call fails.
- A connection that fails, or a proxy saying ComfyUI is gone (502, 503, 504), means
  unavailable: the job waits and tries later without using an attempt.
"""

import asyncio
import io
import json
import time
import uuid
from collections.abc import Awaitable, Callable
from importlib import resources
from typing import Any, Final

import httpx
from PIL import Image

from taleweaver_server.domain.errors import ImageFailedError, ImagesUnavailableError
from taleweaver_server.domain.pictures import PictureRequest

WEBP_QUALITY: Final = 85
GONE: Final = frozenset({502, 503, 504})  # a proxy answering for a ComfyUI that isn't there
HTTP_TIMEOUT: Final = 30.0
PING_TIMEOUT: Final = 3.0


def _workflow() -> dict[str, Any]:
    text = resources.files(__package__).joinpath("workflow.json").read_text()
    return dict(json.loads(text))


def fill(workflow: dict[str, Any], request: PictureRequest, checkpoint: str) -> dict[str, Any]:
    """The workflow with this request's model, prompts, size and seed (a fresh copy). Nodes
    are found by the title in their `_meta`, so the file's node ids can be anything."""
    graph: dict[str, Any] = json.loads(json.dumps(workflow))
    node = {n["_meta"]["title"]: n["inputs"] for n in graph.values()}
    node["checkpoint"]["ckpt_name"] = checkpoint
    node["positive"]["text"] = request.prompt
    node["negative"]["text"] = request.negative
    node["latent"].update(width=request.width, height=request.height)
    node["sampler"]["seed"] = request.seed
    return graph


def to_webp(data: bytes) -> bytes:
    with Image.open(io.BytesIO(data)) as image:
        out = io.BytesIO()
        image.convert("RGB").save(out, "WEBP", quality=WEBP_QUALITY)
        return out.getvalue()


class ComfyUI:
    def __init__(  # noqa: PLR0913 - where it is, how to reach it, and how long to wait
        self,
        url: str,
        token: str | None,
        checkpoint: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        poll_seconds: float = 1.0,
        run_timeout: float = 180.0,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._url, self._checkpoint = url.rstrip("/"), checkpoint
        self._headers = {"Authorization": f"Bearer {token}"} if token else {}
        self._transport, self._poll, self._run_timeout = transport, poll_seconds, run_timeout
        self._monotonic, self._sleep = monotonic, sleep
        self._workflow = _workflow()

    @property
    def checkpoint(self) -> str:
        return self._checkpoint

    def _client(self, timeout: float = HTTP_TIMEOUT) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self._url, headers=self._headers, timeout=timeout, transport=self._transport
        )

    async def ping(self) -> bool:
        try:
            async with self._client(PING_TIMEOUT) as client:
                return (await client.get("/system_stats")).status_code == httpx.codes.OK
        except httpx.HTTPError:
            return False

    async def generate(self, request: PictureRequest) -> bytes:
        try:
            async with self._client() as client:
                prompt_id = await self._submit(client, request)
                image = await self._wait(client, prompt_id)
                data = await self._fetch(client, image)
        except httpx.TransportError as e:
            raise ImagesUnavailableError(type(e).__name__) from None
        return await asyncio.to_thread(to_webp, data)

    async def _call(
        self, client: httpx.AsyncClient, method: str, path: str, **kw: Any
    ) -> httpx.Response:
        response = await client.request(method, path, **kw)
        if response.status_code in GONE:
            raise ImagesUnavailableError(f"{path}: {response.status_code}")
        if response.is_error:
            raise ImageFailedError(f"{path}: {response.status_code}")
        return response

    async def _submit(self, client: httpx.AsyncClient, request: PictureRequest) -> str:
        body = {
            "prompt": fill(self._workflow, request, self._checkpoint),
            "client_id": str(uuid.uuid4()),
        }
        answer = (await self._call(client, "POST", "/prompt", json=body)).json()
        if answer.get("node_errors") or not answer.get("prompt_id"):
            raise ImageFailedError("the workflow was refused")
        return str(answer["prompt_id"])

    async def _wait(self, client: httpx.AsyncClient, prompt_id: str) -> dict[str, Any]:
        started: float | None = None
        while True:
            history = (await self._call(client, "GET", f"/history/{prompt_id}")).json()
            if prompt_id in history:
                return _first_image(history[prompt_id])
            queue = (await self._call(client, "GET", "/queue")).json()
            running = _holds(queue.get("queue_running", []), prompt_id)
            if not running and not _holds(queue.get("queue_pending", []), prompt_id):
                # in neither queue: it finished just now, or someone cleared it from ComfyUI
                history = (await self._call(client, "GET", f"/history/{prompt_id}")).json()
                if prompt_id in history:
                    return _first_image(history[prompt_id])
                raise ImageFailedError("the prompt left ComfyUI's queue unfinished")
            if started is None and running:
                started = self._monotonic()
            if started is not None and self._monotonic() - started > self._run_timeout:
                await self._cancel(client, prompt_id)
                raise ImageFailedError(f"still running after {self._run_timeout:.0f}s")
            await self._sleep(self._poll)

    async def _cancel(self, client: httpx.AsyncClient, prompt_id: str) -> None:
        await self._call(client, "POST", "/queue", json={"delete": [prompt_id]})
        queue = (await self._call(client, "GET", "/queue")).json()
        if _holds(queue.get("queue_running", []), prompt_id):
            await self._call(client, "POST", "/interrupt")

    async def _fetch(self, client: httpx.AsyncClient, image: dict[str, Any]) -> bytes:
        params = {k: str(image.get(k, "")) for k in ("filename", "subfolder", "type")}
        return (await self._call(client, "GET", "/view", params=params)).content


def _holds(entries: list[Any], prompt_id: str) -> bool:
    return any(len(e) > 1 and e[1] == prompt_id for e in entries)


def _first_image(record: dict[str, Any]) -> dict[str, Any]:
    if record.get("status", {}).get("status_str") == "error":
        raise ImageFailedError("the workflow failed")
    for output in record.get("outputs", {}).values():
        for image in output.get("images", []):
            return dict(image)
    raise ImageFailedError("the workflow made no image")
