# The TaleWeaver server image. Build from the repo root:
#   docker build -f deploy/server.Dockerfile .
# The client and protocol wheels this server offers at /client/simple/ (released together).
FROM python:3.12-slim AS wheels
COPY --from=ghcr.io/astral-sh/uv:0.9.0 /uv /usr/local/bin/uv
WORKDIR /src
COPY pyproject.toml uv.lock .python-version ./
COPY packages ./packages
RUN uv build --wheel --package taleweaver-protocol --out-dir /client-wheels \
 && uv build --wheel --package taleweaver --out-dir /client-wheels

FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.9.0 /uv /usr/local/bin/uv

ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app
COPY pyproject.toml uv.lock .python-version ./
COPY packages ./packages
RUN uv sync --frozen --no-dev --package taleweaver-server

COPY --from=wheels /client-wheels /client-wheels
ENV TALEWEAVER_CLIENT_WHEELS_DIR=/client-wheels

RUN useradd --system --uid 10001 taleweaver
# The embedding model's cache: a named volume mounted here inherits this ownership.
RUN mkdir -p /models && chown taleweaver /models
USER taleweaver

EXPOSE 8000
CMD ["taleweaver-server"]
