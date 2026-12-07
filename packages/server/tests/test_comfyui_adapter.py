"""The ComfyUI adapter against a fake ComfyUI that speaks its HTTP API: submit a workflow,
wait (forever while queued, a while once running), fetch the image, hand back WebP."""

import io
import json
from typing import Any

import httpx
import pytest
from PIL import Image
from taleweaver_server.adapters.images.comfyui import ComfyUI
from taleweaver_server.domain.errors import ImageFailedError, ImagesUnavailableError
from taleweaver_server.domain.pictures import PictureRequest

REQUEST = PictureRequest(
    prompt="Halberd on cloth, grim oil",
    negative="text, blur",
    width=1024,
    height=1024,
    seed=42,
    style_hash="0123456789abcdef",
)


def png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (16, 16), (200, 30, 30)).save(out, "PNG")
    return out.getvalue()


class FakeComfy:
    """Answers like ComfyUI. `pending` and `running` say how many polls the prompt spends
    in each queue before its history appears."""

    def __init__(self, *, pending: int = 0, running: int = 1, history_status: str = "success"):
        self.pending, self.running, self.history_status = pending, running, history_status
        self.posted: dict[str, Any] | None = None
        self.headers: list[httpx.Headers] = []
        self.deleted: list[str] = []
        self.interrupted = 0
        self.prompt_status = 200
        self.prompt_body: dict[str, Any] = {"prompt_id": "p1", "number": 1, "node_errors": {}}
        self.vanished = False  # someone cleared ComfyUI's queue: no history, ever

    def handler(self, request: httpx.Request) -> httpx.Response:  # noqa: PLR0911 - per endpoint
        self.headers.append(request.headers)
        path = request.url.path
        if path == "/prompt":
            self.posted = json.loads(request.content)
            return httpx.Response(self.prompt_status, json=self.prompt_body)
        if path == "/history/p1":
            if self.pending > 0 or self.running > 0 or self.vanished:
                return httpx.Response(200, json={})
            outputs = {
                "9": {"images": [{"filename": "tw_1.png", "subfolder": "", "type": "output"}]}
            }
            return httpx.Response(
                200,
                json={"p1": {"outputs": outputs, "status": {"status_str": self.history_status}}},
            )
        if path == "/queue" and request.method == "GET":
            entry = [1, "p1", {}, {}, []]
            if self.pending > 0:
                self.pending -= 1
                return httpx.Response(200, json={"queue_running": [], "queue_pending": [entry]})
            if self.running > 0:
                self.running -= 1
                return httpx.Response(200, json={"queue_running": [entry], "queue_pending": []})
            return httpx.Response(200, json={"queue_running": [], "queue_pending": []})
        if path == "/queue" and request.method == "POST":
            self.deleted += json.loads(request.content)["delete"]
            return httpx.Response(200)
        if path == "/interrupt":
            self.interrupted += 1
            return httpx.Response(200)
        if path == "/view":
            assert request.url.params["filename"] == "tw_1.png"
            return httpx.Response(200, content=png())
        if path == "/system_stats":
            return httpx.Response(200, json={"system": {}})
        return httpx.Response(404)


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds


def comfy(fake: FakeComfy, clock: Clock | None = None, **kw: Any) -> ComfyUI:
    clock = clock or Clock()
    return ComfyUI(
        "http://comfy:8188",
        kw.pop("token", None),
        "sd_xl_base_1.0.safetensors",
        transport=httpx.MockTransport(fake.handler),
        monotonic=clock,
        sleep=clock.sleep,
        **kw,
    )


def nodes_of(graph: dict[str, Any], class_type: str) -> list[dict[str, Any]]:
    return [n["inputs"] for n in graph.values() if n["class_type"] == class_type]


async def test_fills_the_workflow_and_returns_webp() -> None:
    fake = FakeComfy()
    data = await comfy(fake).generate(REQUEST)
    assert data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    assert fake.posted is not None
    graph = fake.posted["prompt"]
    texts = sorted(n["text"] for n in nodes_of(graph, "CLIPTextEncode"))
    assert texts == sorted([REQUEST.prompt, REQUEST.negative])
    (latent,) = nodes_of(graph, "EmptyLatentImage")
    assert (latent["width"], latent["height"], latent["batch_size"]) == (1024, 1024, 1)
    (sampler,) = nodes_of(graph, "KSampler")
    assert sampler["seed"] == 42
    (loader,) = nodes_of(graph, "CheckpointLoaderSimple")
    assert loader["ckpt_name"] == "sd_xl_base_1.0.safetensors"


async def test_waits_while_queued_without_timing_out() -> None:
    clock = Clock()
    fake = FakeComfy(pending=500, running=1)  # 500 polls behind someone else's work
    data = await comfy(fake, clock, run_timeout=180.0).generate(REQUEST)
    assert data[8:12] == b"WEBP" and clock.now > 180 and fake.deleted == []


async def test_running_too_long_cancels_and_fails() -> None:
    clock = Clock()
    fake = FakeComfy(running=10_000)
    with pytest.raises(ImageFailedError):
        await comfy(fake, clock, run_timeout=180.0).generate(REQUEST)
    assert fake.deleted == ["p1"] and fake.interrupted == 1
    assert 180 <= clock.now < 200


async def test_a_prompt_cleared_from_comfyuis_queue_fails_instead_of_waiting() -> None:
    clock = Clock()
    fake = FakeComfy(pending=3, running=0)
    fake.vanished = True
    with pytest.raises(ImageFailedError):
        await comfy(fake, clock, run_timeout=180.0).generate(REQUEST)
    assert clock.now < 60


async def test_connection_refused_is_unavailable() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    adapter = ComfyUI("http://comfy:8188", None, "x", transport=httpx.MockTransport(refuse))
    with pytest.raises(ImagesUnavailableError):
        await adapter.generate(REQUEST)
    assert await adapter.ping() is False


@pytest.mark.parametrize("status", [502, 503, 504])
async def test_a_proxy_without_comfyui_behind_it_is_unavailable(status: int) -> None:
    fake = FakeComfy()
    fake.prompt_status = status
    with pytest.raises(ImagesUnavailableError):
        await comfy(fake).generate(REQUEST)


async def test_node_errors_fail() -> None:
    fake = FakeComfy()
    fake.prompt_status = 400
    fake.prompt_body = {
        "error": {"type": "prompt_outputs_failed_validation"},
        "node_errors": {"4": {}},
    }
    with pytest.raises(ImageFailedError):
        await comfy(fake).generate(REQUEST)


async def test_an_error_in_the_history_fails() -> None:
    with pytest.raises(ImageFailedError):
        await comfy(FakeComfy(history_status="error")).generate(REQUEST)


async def test_token_is_sent_as_bearer() -> None:
    fake = FakeComfy()
    await comfy(fake, token="s3cret").generate(REQUEST)
    assert all(h["authorization"] == "Bearer s3cret" for h in fake.headers)
    plain = FakeComfy()
    await comfy(plain).generate(REQUEST)
    assert all("authorization" not in h for h in plain.headers)


async def test_ping() -> None:
    assert await comfy(FakeComfy()).ping() is True
