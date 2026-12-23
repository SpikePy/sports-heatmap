FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/data \
    HOST=0.0.0.0 \
    PORT=8000 \
    NO_BROWSER=1 \
    TZ=UTC \
    SYNC_ON_START=1 \
    SYNC_PRUNE=1 \
    SYNC_CRON="0 3 * * *"

WORKDIR /app

RUN apt-get update && \
    apt-get install -y --no-install-recommends tzdata && \
    rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY download_gpx.py build_data.py serve.py sync_scheduler.py docker-entrypoint.sh ./
COPY site/ ./site/

# Ensure no personal data can ever exist inside the image
RUN rm -rf /app/gpx /app/.garmin_tokens /app/site/data && \
    chmod +x /app/docker-entrypoint.sh /app/download_gpx.py /app/serve.py /app/sync_scheduler.py && \
    mkdir -p /data/gpx /data/.garmin_tokens

VOLUME ["/data"]
EXPOSE 8000

ENTRYPOINT ["/app/docker-entrypoint.sh"]
CMD ["serve"]
