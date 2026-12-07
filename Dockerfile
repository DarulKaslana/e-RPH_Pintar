FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg poppler-utils libreoffice-writer fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY static ./static
COPY scripts ./scripts
COPY data/dskp_seed.json ./data/dskp_seed.json
COPY pyproject.toml .

RUN chmod +x /app/scripts/start_cloud.sh

EXPOSE 8000

CMD ["/app/scripts/start_cloud.sh"]
