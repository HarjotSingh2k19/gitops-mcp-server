# syntax=docker/dockerfile:1

# ---- build stage: resolve and install dependencies into a virtualenv ----
FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.11.11 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app

# Dependencies first, so this layer is cached until the lock file changes.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-editable --no-install-project

COPY src ./src
RUN uv sync --frozen --no-dev --no-editable

# ---- runtime stage: only the virtualenv, no uv, no compilers, no source tree ----
FROM python:3.12-slim
# Apply OS security fixes published since the base image was built, then drop the
# package index so it does not stay in the image.
RUN apt-get update \
 && apt-get upgrade -y --no-install-recommends \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --gid 10001 mcp \
 && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin mcp
COPY --from=build /app/.venv /app/.venv

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    GITOPS_MCP_TRANSPORT=http \
    GITOPS_MCP_HTTP_HOST=0.0.0.0 \
    GITOPS_MCP_HTTP_PORT=8080

# Numeric user so Kubernetes can enforce runAsNonRoot.
USER 10001:10001
EXPOSE 8080

# Used by plain `docker run`. Kubernetes uses the probes in the Helm chart instead.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('GITOPS_MCP_HTTP_PORT', '8080'), timeout=3)"]

# Required at run time: GITOPS_MCP_AUTH_TOKEN and GITOPS_MCP_ALLOWED_HOSTS
# (the server refuses to start without them).
ENTRYPOINT ["gitops-mcp-server"]
