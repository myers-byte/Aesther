FROM python:3.12-alpine@sha256:3ed2b2d6f92e4b4fce1ae0ea0e6759f05799626387ec288962e947565ab7d3dc
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN apk upgrade --no-cache \
    && python -m pip install --no-cache-dir nats-py==2.9.0 \
    && adduser -S -D -u 10002 aether-agent
COPY agents/orchestrator.py agents/policy.json workers/jetstream_runtime.py ./
USER 10002
CMD ["python", "orchestrator.py"]
