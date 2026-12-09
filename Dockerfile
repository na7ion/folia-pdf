# Folia PDF — production image (used by Render; works on any Docker host).
#   docker build -t folia . && docker run -p 8600:8600 folia

# ---- 1. Build the React front end ------------------------------------------
FROM node:22-bookworm-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# ---- 2. Python runtime with Tesseract, LibreOffice and headless Chromium ----
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    HOME=/home/folia

RUN apt-get update && apt-get install -y --no-install-recommends \
        tesseract-ocr tesseract-ocr-osd tesseract-ocr-eng tesseract-ocr-deu tesseract-ocr-fra \
        tesseract-ocr-spa tesseract-ocr-ita tesseract-ocr-por tesseract-ocr-nld tesseract-ocr-pol \
        tesseract-ocr-rus tesseract-ocr-ukr tesseract-ocr-tur tesseract-ocr-ara tesseract-ocr-hin \
        tesseract-ocr-chi-sim tesseract-ocr-chi-tra tesseract-ocr-jpn tesseract-ocr-kor \
        tesseract-ocr-swe tesseract-ocr-dan tesseract-ocr-nor tesseract-ocr-fin tesseract-ocr-ces \
        tesseract-ocr-ell tesseract-ocr-heb tesseract-ocr-vie tesseract-ocr-tha tesseract-ocr-ind \
        tesseract-ocr-ron tesseract-ocr-hun \
        libreoffice-core libreoffice-writer libreoffice-calc libreoffice-impress \
        libatomic1 fonts-dejavu fonts-liberation fonts-noto-core fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY server/requirements.txt server/requirements.txt
RUN pip install -r server/requirements.txt \
    && python -m playwright install --with-deps --only-shell chromium \
    && rm -rf /var/lib/apt/lists/*

COPY server/ server/
COPY --from=web /web/dist web/dist

RUN useradd --create-home --home-dir /home/folia folia \
    && mkdir -p /app/var/data && chown -R folia:folia /app/var /ms-playwright
USER folia

# Public deployment: accept clients from any network (the app's default is LAN-only).
ENV FOLIA_ALLOWED_NETWORKS="0.0.0.0/0,::/0" \
    FOLIA_TESSDATA=/usr/share/tesseract-ocr/5/tessdata \
    FOLIA_SOFFICE=/usr/bin/soffice \
    FOLIA_WORKERS=1 \
    PORT=8600

WORKDIR /app/server
EXPOSE 8600
CMD ["sh", "-c", "exec python -m uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*' --no-access-log"]
