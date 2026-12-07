"""Opt-in: one real picture from a running ComfyUI (free, but needs the GPU and the model).

TALEWEAVER_LIVE_COMFYUI=1 TALEWEAVER_IMAGES_URL=http://localhost:8188 uv run pytest -m live
"""

import os

import pytest
from taleweaver_server.adapters.images.comfyui import ComfyUI
from taleweaver_server.domain.pictures import PictureRequest

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("TALEWEAVER_LIVE_COMFYUI") != "1", reason="live test not enabled"
    ),
]


async def test_live_picture() -> None:
    comfy = ComfyUI(
        os.environ.get("TALEWEAVER_IMAGES_URL", "http://localhost:8188"),
        os.environ.get("TALEWEAVER_IMAGES_TOKEN") or None,
        os.environ.get("TALEWEAVER_IMAGES_CHECKPOINT", "sd_xl_base_1.0.safetensors"),
        run_timeout=600.0,  # a first run loads the model
    )
    assert await comfy.ping()
    request = PictureRequest(
        prompt="a halberd, alone, centered on worn dark parchment, grim oil painting",
        negative="text, watermark, blurry",
        width=1024,
        height=1024,
        seed=1,
        style_hash="live",
    )
    data = await comfy.generate(request)
    assert data[:4] == b"RIFF" and data[8:12] == b"WEBP" and len(data) > 10_000
