FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN pip install --no-cache-dir nats-py==2.9.0 && useradd --system --uid 10003 --create-home aether-cpu
COPY --chown=aether-cpu:aether-cpu workers/cpu/worker.py workers/jetstream_runtime.py ./
USER aether-cpu
CMD ["python", "worker.py"]
