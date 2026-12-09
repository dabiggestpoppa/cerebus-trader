# CEREBUS private application image (BA-55 §12).
#
# The proprietary canonical corpus is deliberately NOT copied into the image:
# it is mounted read-only at /app/corpus by the private-staging compose file.
# That keeps the image free of corpus material, so it can never be published
# with the research inside it.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# curl is used by the container health check; postgresql-client provides
# psql/pg_dump for backup and restoration against the internal database.
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl postgresql-client \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY scripts ./scripts
COPY configs ./configs

RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin cerebus \
    && mkdir -p /app/data /app/logs \
    && chown -R cerebus:cerebus /app

USER cerebus

EXPOSE 8000

# Readiness reflects every dependency; it never contains a secret.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/forge/v1/application/readiness || exit 1

# Container-interface application binding: Docker port forwarding publishes
# the loopback-mapped compose port (127.0.0.1:8443:8000) on the host, so the
# application must listen on the container interface (0.0.0.0) for the
# forwarder to reach it.  This is not public exposure.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
