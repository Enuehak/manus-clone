# VPS / container worker image (HTTP protocol used by app/workers/http_worker.py)
#   docker build -f deploy/worker/Dockerfile -t manus-worker .
#   docker run -e WORKER_TOKEN=... -e WORKER_NAME=vps-seoul -p 8088:8088 manus-worker
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app \
    WORKER_MAX_CONCURRENT=2 WORKER_SCRIPT=/app/app/workers/entrypoint.py
WORKDIR /app

COPY backend/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt && rm /app/requirements.txt

COPY backend /app/app

RUN useradd -u 1001 -m worker && mkdir -p /data && chown 1001:0 /data
USER 1001

EXPOSE 8088
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8088/health',timeout=3)"
CMD ["uvicorn", "app.workers.vps_server:app", "--host", "0.0.0.0", "--port", "8088"]
