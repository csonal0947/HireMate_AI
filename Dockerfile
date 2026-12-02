# ---- 1. build the React dashboard ----
FROM node:22-alpine AS frontend
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ---- 2. Python API (serves the built dashboard too) ----
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    FASTEMBED_CACHE_PATH=/app/.cache/fastembed
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
# Bake the embedding model into the image so cold starts don't download it.
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5')"
COPY hiremate/ hiremate/
COPY eval/ eval/
COPY scripts/ scripts/
COPY --from=frontend /frontend/dist frontend/dist
EXPOSE 8000
CMD ["sh", "-c", "uvicorn hiremate.api:app --host 0.0.0.0 --port ${PORT:-8000}"]
