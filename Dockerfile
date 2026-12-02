# syntax=docker/dockerfile:1

# ---- Stage 1: minify the app's JS/CSS with esbuild (build-time only) --------
FROM node:22-slim AS assets
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci --no-audit --no-fund || npm install --no-audit --no-fund
COPY frontend/ ./
COPY EBIL_CLAIMS/core/static/core /build/EBIL_CLAIMS/core/static/core
RUN node build.mjs dist

# ---- Stage 2: the Python application ----------------------------------------
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Dependencies first (cached unless requirements.txt changes)
COPY requirements.txt /app/
RUN pip install -r requirements.txt

# Code. .dockerignore keeps .env, databases, the virtualenv, node_modules,
# tests and scratch files OUT of the image. Secrets come at run time.
COPY . /app/
# Minified assets from stage 1 (templates use them automatically when DEBUG=False)
COPY --from=assets /build/EBIL_CLAIMS/core/static/core/dist /app/EBIL_CLAIMS/core/static/core/dist

# Static files for WhiteNoise (hashed names + gzip/brotli). Throw-away key for this step only.
RUN SECRET_KEY=collectstatic-build-only DEBUG=False \
    python EBIL_CLAIMS/manage.py collectstatic --noinput

# Unprivileged user
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/EBIL_CLAIMS/media \
    && chown -R appuser /app \
    && chmod +x /app/docker-entrypoint.sh
USER appuser

EXPOSE 8000
WORKDIR /app/EBIL_CLAIMS

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4).status == 200 else 1)"

ENTRYPOINT ["/app/docker-entrypoint.sh"]
# Production WSGI server; settings in gunicorn.conf.py
CMD ["gunicorn", "EBIL_CLAIMS.wsgi:application", "--config", "/app/gunicorn.conf.py"]
