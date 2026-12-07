# SureClaim web UI + same-origin API proxy. Build from the repository root:
#   docker build -f web/Dockerfile -t insurance-web .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY web/requirements.txt ./requirements.txt
RUN pip install -r requirements.txt

COPY web/server.py web/index.html ./
COPY web/static ./static

# SEC-10: run as an unprivileged user; the UI is stateless and writes nothing.
RUN useradd --system --uid 10001 --no-create-home appuser
USER appuser

# Listen on all interfaces inside the container; upstream URLs come from <SERVICE>_SERVICE_URL (docker-compose.yml).
ENV WEB_HOST=0.0.0.0 \
    WEB_PORT=3000

EXPOSE 3000

HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:3000/health', timeout=2).status == 200 else 1)"

CMD ["python", "server.py"]
