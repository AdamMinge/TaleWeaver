import taleweaver_engine
import taleweaver_protocol
import taleweaver_server


def test_packages_share_one_version() -> None:
    """The three packages and the web client are released together."""
    import json
    from pathlib import Path

    web = Path(__file__).resolve().parent.parent / "web" / "package.json"
    versions = {m.__version__ for m in (taleweaver_protocol, taleweaver_engine, taleweaver_server)}
    versions.add(json.loads(web.read_text())["version"])
    assert versions == {"0.1.0"}


def test_the_server_declares_pyyaml() -> None:
    import tomllib
    from pathlib import Path

    pyproject = Path(__file__).resolve().parent.parent / "packages/server/pyproject.toml"
    deps = tomllib.loads(pyproject.read_text())["project"]["dependencies"]
    assert any(d.lower().startswith("pyyaml") for d in deps)  # the sandbox reads YAML itself


def test_entrypoints_log_rather_than_print() -> None:
    """Start-up lines go to the log (Docker shows them with the rest); only a fatal settings
    error before logging exists is printed, to stderr."""
    import ast
    from pathlib import Path

    root = (
        Path(__file__).resolve().parent.parent / "packages/server/src/taleweaver_server/entrypoints"
    )
    for name in ("serve.py", "worker.py"):
        tree = ast.parse((root / name).read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "print":
                assert any(k.arg == "file" for k in node.keywords), (name, node.lineno)
