"""Import confinement: which modules may import a given third-party (or stdlib) package.

Each rule maps a top-level import name to the module prefixes allowed to import it. Add new
rows to RULES; never add exceptions elsewhere.
"""

import ast
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path

RULES: dict[str, list[str]] = {
    "random": ["taleweaver_engine.dice"],
    "anthropic": [
        "taleweaver_server.adapters.llm.anthropic",
        "taleweaver_server.entrypoints.wiring",  # the composition root builds the SDK client
    ],
    "openai": [
        "taleweaver_server.adapters.llm.openai",
        "taleweaver_server.adapters.llm.local",  # local servers speak Chat Completions
        "taleweaver_server.entrypoints.wiring",  # the composition root builds the SDK client
    ],
    "sqlalchemy": ["taleweaver_server.adapters.db"],
    "alembic": ["taleweaver_server.adapters.db"],
    "asyncpg": ["taleweaver_server.adapters.db"],
    "fastapi": ["taleweaver_server.entrypoints"],
    "uvicorn": ["taleweaver_server.entrypoints"],
    "yaml": ["taleweaver_engine.packs", "taleweaver_server.adapters.sandbox"],
    # The browser is the client: nothing here calls the API over HTTP. The one HTTP client is
    # the image adapter's, talking to ComfyUI.
    "httpx": ["taleweaver_server.adapters.images"],
    "PIL": ["taleweaver_server.adapters.images"],  # ComfyUI's PNG to WebP
    "httpx2": ["taleweaver_server.adapters.llm.anthropic"],  # the SDK's transport errors
    "pgvector": ["taleweaver_server.adapters.db"],
    "fastembed": ["taleweaver_server.adapters.embeddings.fastembed"],
    "websockets": [],  # nor over a socket
    "jinja2": ["taleweaver_server.entrypoints"],  # the admin pages' templates
    "multipart": ["taleweaver_server.entrypoints"],  # the admin pages' form posts
}


def _module_name(path: Path, src_root: Path) -> str:
    parts = list(path.relative_to(src_root).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _imported_top_levels(tree: ast.AST) -> Iterator[str]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            yield node.module.split(".")[0]


def _allowed(module: str, prefixes: Sequence[str]) -> bool:
    return any(module == p or module.startswith(p + ".") for p in prefixes)


def violations(src_roots: Sequence[Path], rules: Mapping[str, Sequence[str]]) -> list[str]:
    found: list[str] = []
    for root in src_roots:
        for path in sorted(root.rglob("*.py")):
            module = _module_name(path, root)
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for name in sorted(set(_imported_top_levels(tree))):
                prefixes = rules.get(name)
                if prefixes is not None and not _allowed(module, prefixes):
                    found.append(
                        f"{module} imports {name} (allowed only in {', '.join(prefixes) or 'no module'})"
                    )
    return found
