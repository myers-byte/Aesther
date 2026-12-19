FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN pip install --no-cache-dir nats-py==2.9.0 && useradd --system --uid 10002 --create-home aether-agent
COPY --chown=aether-agent:aether-agent agents/orchestrator.py agents/policy.json workers/jetstream_runtime.py ./
USER aether-agent
CMD ["python", "orchestrator.py"]
