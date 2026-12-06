# StudentFlow in one container. Runs offline; data stays in the ./data volume on this machine.
FROM node:22-slim AS web
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci --silent
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
COPY backend/ backend/
COPY config/ config/
COPY samples/ samples/
COPY --from=web /app/frontend/dist frontend/dist
RUN cd backend && uv sync --frozen --no-dev -q || (cd backend && uv sync --no-dev -q)
ENV SF_HOST=0.0.0.0 SF_PORT=8000
EXPOSE 8000
WORKDIR /app/backend
CMD ["uv", "run", "--no-sync", "studentflow"]
