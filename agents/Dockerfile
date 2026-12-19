FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir nats-py==2.9.0 && useradd --system --uid 10002 --create-home aether-agent
COPY --chown=aether-agent:aether-agent agents/orchestrator.py agents/policy.json workers/jetstream_runtime.py ./
USER aether-agent
CMD ["python", "orchestrator.py"]
