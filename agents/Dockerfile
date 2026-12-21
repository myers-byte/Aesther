FROM chainguard/wolfi-base:latest@sha256:08fde33c72c0d405d41a7176291e445d12572ce9adc8fe494aa0be6e92f826a5
USER root
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apk add --no-cache python-3.12 py3.12-pip ca-certificates-bundle
WORKDIR /app
RUN python3.12 -m pip install --break-system-packages --no-cache-dir nats-py==2.9.0 && adduser -D -u 10002 aether-agent
COPY --chown=aether-agent:aether-agent agents/orchestrator.py agents/policy.json workers/jetstream_runtime.py ./
USER aether-agent
CMD ["python3.12", "orchestrator.py"]
