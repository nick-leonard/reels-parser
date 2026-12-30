FROM python:3.12-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir .

# HOME holds the downloaded Whisper model; world-writable so the container can run as any user id
ENV HOME=/cache PYTHONUNBUFFERED=1 DATA_DIR=/data
RUN mkdir -p /cache /data && chmod 777 /cache /data
VOLUME /cache

EXPOSE 8000
# 0.0.0.0 is inside the container only: compose.yml publishes no ports, so just Caddy can reach it
CMD ["sh", "-c", "exec reels serve --host 0.0.0.0 --every ${CHECK_EVERY_MINUTES:-60}"]
