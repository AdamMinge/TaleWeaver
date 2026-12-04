"""The client's install index: a PEP 503 "simple" index of the wheels in the image."""

import hashlib
import re
from pathlib import Path

from api_helpers import memory_app
from starlette.testclient import TestClient

CLIENT = "taleweaver-0.1.0-py3-none-any.whl"
PROTOCOL = "taleweaver_protocol-0.1.0-py3-none-any.whl"


def served(tmp_path: Path, wheels: bool = True) -> TestClient:
    folder = tmp_path / "wheels"
    folder.mkdir()
    if wheels:
        (folder / CLIENT).write_bytes(b"client wheel bytes")
        (folder / PROTOCOL).write_bytes(b"protocol wheel bytes")
        (folder / "notes.txt").write_text("not a wheel")
    (tmp_path / "secret.whl").write_bytes(b"outside the folder")
    return TestClient(memory_app(client_wheels_dir=str(folder)).app)


def test_the_simple_index_lists_both_projects(tmp_path: Path) -> None:
    page = served(tmp_path).get("/client/simple/")
    assert page.status_code == 200
    assert 'href="taleweaver/"' in page.text and 'href="taleweaver-protocol/"' in page.text


def test_a_project_page_links_each_wheel_with_its_hash(tmp_path: Path) -> None:
    client = served(tmp_path)
    page = client.get("/client/simple/taleweaver/").text
    digest = hashlib.sha256(b"client wheel bytes").hexdigest()
    assert f'href="../../files/{CLIENT}#sha256={digest}"' in page
    assert PROTOCOL not in page
    protocol = client.get("/client/simple/taleweaver-protocol/").text
    assert PROTOCOL in protocol and CLIENT not in protocol


def test_wheels_download_and_unknown_names_are_404(tmp_path: Path) -> None:
    client = served(tmp_path)
    got = client.get(f"/client/files/{CLIENT}")
    assert got.status_code == 200 and got.content == b"client wheel bytes"
    for bad in (
        "../secret.whl",
        "%2e%2e/secret.whl",
        "..%2fsecret.whl",
        "notes.txt",
        "missing.whl",
    ):
        assert client.get(f"/client/files/{bad}").status_code == 404, bad
    assert client.get("/client/simple/nothing/").status_code == 404


def test_names_are_normalized(tmp_path: Path) -> None:
    page = served(tmp_path).get("/client/simple/Taleweaver_Protocol/")
    assert page.status_code == 200 and PROTOCOL in page.text


def test_the_client_page_shows_the_install_line(tmp_path: Path) -> None:
    page = served(tmp_path).get("/client").text
    assert "uv tool install taleweaver --index http://testserver/client/simple/" in page
    assert "taleweaver update" in page


def test_no_wheels_dir_says_so(tmp_path: Path) -> None:
    client = served(tmp_path, wheels=False)
    assert client.get("/client/simple/").status_code == 404
    page = client.get("/client")
    assert page.status_code == 200 and "isn't published on this server" in page.text
    assert not re.search(r"uv tool install", page.text)
