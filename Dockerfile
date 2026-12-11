# Builds the single-container TENDEROS application: the FastAPI backend serving the built React frontend.
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.5.11 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/ ./
COPY scripts/ /app/scripts/
COPY --from=web /web/dist /app/frontend-dist
ENV PATH="/app/backend/.venv/bin:$PATH"
RUN useradd --system --uid 10001 tenderos && mkdir -p /data/documents && chown -R tenderos /data /app/backend/data
USER tenderos
EXPOSE 8410
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8410"]
