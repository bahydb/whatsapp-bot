# The bot and its dashboard, with ffmpeg and yt-dlp. Works on normal PCs (amd64) and ARM servers (arm64).
FROM python:3.12-slim-bookworm

ENV BOT_DATA_DIR=/data \
    PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 \
    PORT=8080

WORKDIR /app

# Static multi-arch ffmpeg/ffprobe binaries (replaces Debian's heavy ffmpeg package)
COPY --from=mwader/static-ffmpeg:7.1 /ffmpeg /ffprobe /usr/local/bin/

# Static multi-arch Deno binary (required by yt-dlp for YouTube JS signature/n challenges)
COPY --from=denoland/deno:bin /deno /usr/local/bin/deno

# Install runtime media/HTTP dependencies (webpmux, curl) and strip package metadata in the same layer
RUN apt-get update && apt-get install -y --no-install-recommends \
    webp \
    curl \
    ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
           /usr/share/doc/* \
           /usr/share/man/* \
           /usr/share/locale/*

# Install Python dependencies
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

# AI model for the sticker command's background removal (ISNet general-use, 179 MB)
ADD --chmod=644 --checksum=sha256:60920e99c45464f2ba57bee2ad08c919a52bbf852739e96947fbb4358c0d964a \
    https://github.com/danielgatis/rembg/releases/download/v0.0.0/isnet-general-use.onnx \
    /app/models/isnet-general-use.onnx

# Copy application code cleanly (all runtime user data is excluded via .dockerignore)
COPY app/ /app/app/
COPY gunicorn.conf.py run_server.py /app/
COPY scripts/patch_waha_sound_stickers.py scripts/reset_password.py /app/scripts/

RUN mkdir -p /data/assets

VOLUME ["/data"]
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD curl -sf http://127.0.0.1:8080/ >/dev/null || exit 1

# The settings of the web server are in gunicorn.conf.py
CMD ["gunicorn", "app.main:app"]
