FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PUID=1000 \
    PGID=1000 \
    SCANDESK_HOST=0.0.0.0 \
    SCANDESK_PORT=8765 \
    SCANDESK_DATA_DIR=/data \
    SCANDESK_POLL_SECONDS=15

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY run.py docker_entrypoint.py ./

RUN mkdir -p /data

EXPOSE 8765

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/api/health', timeout=3)" || exit 1

ENTRYPOINT ["python", "docker_entrypoint.py"]
CMD ["python", "run.py", "--no-browser"]
