# Build from the repository root:  docker build -f services/document-service/Dockerfile -t document-service .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

COPY services/document-service/requirements.txt ./requirements.txt
RUN pip install -r requirements.txt

# Includes insurance_ai (Document Validation Agent, rules backend by default).
COPY shared/ ./shared/
RUN pip install --no-deps ./shared

COPY services/document-service/document_service ./document_service

# SEC-10: unprivileged user; the data volume (DB + document store) is the only writable path.
RUN useradd --system --uid 10001 --no-create-home appuser \
    && mkdir -p /app/data/documents && chown -R appuser /app/data
USER appuser

ENV SERVICE_NAME=document-service \
    DATABASE_URL=sqlite:////app/data/document.db \
    DOCUMENT_ROOT=/app/data/documents \
    AI_BACKEND=rules \
    PORT=8004

EXPOSE 8004
VOLUME ["/app/data"]

HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8004/health', timeout=2).status == 200 else 1)"

CMD ["uvicorn", "document_service.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8004", "--no-access-log", "--no-server-header"]
