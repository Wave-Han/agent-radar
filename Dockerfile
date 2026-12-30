# Stage 1: build the React frontend (dist/)
FROM node:20 AS frontend-build
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ .
RUN npm run build

# Stage 2: python runtime serving the API + built frontend
FROM python:3.13-slim

WORKDIR /app

# Install dependencies first (leverages Docker layer caching)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code + built frontend
COPY agent_radar/ agent_radar/
COPY --from=frontend-build /app/frontend/dist ./frontend/dist
COPY docs_kb/ docs_kb/
# NOTE: .env is NOT copied into the image (secrets stay out).
# Use docker-compose env_file or runtime env vars instead.

# Bind to all interfaces inside the container
ENV AGENT_RADAR_HOST=0.0.0.0
ENV AGENT_RADAR_PORT=8000

# Persistent data: SQLite DB lives here (mount as volume)
VOLUME ["/app/data"]

# Health check: hit the web UI
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/')" || exit 1

EXPOSE 8000

CMD ["python", "-m", "agent_radar.web"]