FROM python:3.11-slim-bookworm AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src

WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt

RUN mkdir /data && chown 10001:10001 /data
COPY src/rioabierto/ src/rioabierto/
USER 10001:10001

# Solo el preparador necesita el escenario completo
FROM base AS prepare
COPY config/scenarios/base.json config/scenarios/base.json
ENTRYPOINT ["python", "-m", "rioabierto.node.deployment"]

FROM base AS node
COPY dashboard/ dashboard/
STOPSIGNAL SIGINT
ENTRYPOINT ["python", "-m", "rioabierto.main", \
            "--node-dir", "/node", "--genesis", "/public/genesis.json", \
            "--start-file", "/public/start_at", \
            "--host", "0.0.0.0", "--port", "9000", "--api-host", "0.0.0.0"]
