# Image des Cloud Run Jobs (vli corpus|crawl|alertes|sync).
FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --extra gcp --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev --extra gcp && useradd --uid 10001 vli
USER vli
ENV PATH="/app/.venv/bin:$PATH"
ENTRYPOINT ["vli"]
