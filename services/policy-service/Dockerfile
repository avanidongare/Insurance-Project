# Build from the repository root:  docker build -f services/policy-service/Dockerfile -t policy-service .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY services/policy-service/requirements.txt ./requirements.txt
RUN pip install -r requirements.txt

COPY shared/ ./shared/
RUN pip install --no-deps ./shared

COPY services/policy-service/policy_service ./policy_service

# SEC-10: run as an unprivileged user; data dir is the only writable path.
RUN useradd --system --uid 10001 --no-create-home appuser \
    && mkdir -p /app/data && chown appuser /app/data
USER appuser

ENV SERVICE_NAME=policy-service \
    DATABASE_URL=sqlite:////app/data/policy.db \
    PORT=8002

EXPOSE 8002
VOLUME ["/app/data"]

HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8002/health', timeout=2).status == 200 else 1)"

CMD ["uvicorn", "policy_service.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8002", "--no-access-log", "--no-server-header"]
