"""The client's install index: the client and protocol wheels built into this server's
image, served as a PEP 503 "simple" index, so a friend installs and updates the client
that was released with this server:

    uv tool install taleweaver --index <server>/client/simple/

Names are only ever matched against the wheels folder's listing, never joined into a
path, so nothing else can be served."""

import functools
import hashlib
import html
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse

router = APIRouter()
PROJECTS = ("taleweaver", "taleweaver-protocol")
NOT_PUBLISHED = "The TaleWeaver client isn't published on this server."


def normalize(name: str) -> str:
    """PEP 503: runs of -, _ and . become one -, lower case."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _wheels(request: Request) -> dict[str, list[Path]]:
    """Project -> its wheels, from the configured folder (empty when there is none)."""
    folder = request.app.state.settings.client_wheels_dir
    found: dict[str, list[Path]] = {}
    if not folder or not Path(folder).is_dir():
        return found
    for wheel in sorted(Path(folder).glob("*.whl")):
        project = normalize(wheel.name.split("-", 1)[0])
        if project in PROJECTS and wheel.is_file():
            found.setdefault(project, []).append(wheel)
    return found


@functools.lru_cache(maxsize=64)
def _sha256(path: Path, size: int, mtime: float) -> str:
    """The wheel's hash, cached while the file is unchanged."""
    del size, mtime  # part of the cache key only
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _hash(wheel: Path) -> str:
    stat = wheel.stat()
    return _sha256(wheel, stat.st_size, stat.st_mtime)


def _page(title: str, body: str) -> HTMLResponse:
    return HTMLResponse(
        f'<!doctype html><html><head><meta charset="utf-8"><title>{html.escape(title)}'
        f"</title></head><body>{body}</body></html>"
    )


@router.get("/client", response_class=HTMLResponse)
async def install_page(request: Request) -> HTMLResponse:
    if not _wheels(request):
        return _page("TaleWeaver client", f"<p>{NOT_PUBLISHED}</p>")
    index = str(request.base_url).rstrip("/") + "/client/simple/"
    line = html.escape(f"uv tool install taleweaver --index {index}")
    steps = [
        '1. Install <a href="https://docs.astral.sh/uv/">uv</a> (one line, Windows or Linux).',
        f"2. Install the client:<pre>{line}</pre>",
        "3. Run <code>taleweaver</code>. Later, <code>taleweaver update</code> keeps it current.",
    ]
    return _page(
        "TaleWeaver client", "<h1>Play TaleWeaver</h1>" + "".join(f"<p>{s}</p>" for s in steps)
    )


@router.get("/client/simple/", response_class=HTMLResponse)
async def projects(request: Request) -> HTMLResponse:
    links = "".join(f'<a href="{p}/">{p}</a><br>' for p in PROJECTS)
    return _page("Simple index", links)


@router.get("/client/simple/{project}/", response_class=HTMLResponse)
async def project_page(request: Request, project: str) -> HTMLResponse:
    """Our two projects always answer, even with no wheels: uv takes the next index (PyPI)
    for a project the first one 404s, and a look-alike must never be installed."""
    name = normalize(project)
    if name not in PROJECTS:
        raise HTTPException(404, "No such project.")
    wheels = _wheels(request).get(name, [])
    links = "".join(
        f'<a href="../../files/{html.escape(w.name)}#sha256={_hash(w)}">'
        f"{html.escape(w.name)}</a><br>"
        for w in wheels
    )
    return _page(f"Links for {name}", links)


@router.get("/client/files/{name}")
async def wheel_file(request: Request, name: str) -> FileResponse:
    for wheels in _wheels(request).values():
        for wheel in wheels:
            if wheel.name == name:  # matched against the listing, never joined
                return FileResponse(wheel, media_type="application/octet-stream", filename=name)
    raise HTTPException(404, "No such file.")
