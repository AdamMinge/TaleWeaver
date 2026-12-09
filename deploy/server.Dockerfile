# The TaleWeaver server image. Build from the repo root:
#   docker build -f deploy/server.Dockerfile .
# The web client is built here and served at / by the same server (released together).
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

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

COPY --from=web /web/dist /web
ENV TALEWEAVER_WEB_DIR=/web

RUN useradd --system --uid 10001 --create-home taleweaver  # a home: Hugging Face downloads keep state there
# The embedding model's cache: a named volume mounted here inherits this ownership.
RUN mkdir -p /models && chown taleweaver /models
USER taleweaver

EXPOSE 8000
CMD ["taleweaver-server"]
