# Image des Cloud Run Jobs (vli corpus|crawl|alertes|sync).
FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1
RUN pip install --no-cache-dir "uv>=0.11,<0.12"
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --extra gcp --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev --extra gcp && useradd --uid 10001 vli
USER vli
ENV PATH="/app/.venv/bin:$PATH"
ENTRYPOINT ["vli"]
