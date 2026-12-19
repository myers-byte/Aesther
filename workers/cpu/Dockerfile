FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 AETHER_MODEL_ROOT=/models
WORKDIR /app
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir nats-py==2.9.0 numpy==1.26.4 onnxruntime==1.20.1 \
    && useradd --system --uid 10003 --create-home aether-cpu \
    && mkdir -p /models && chown aether-cpu:aether-cpu /models
COPY --chown=aether-cpu:aether-cpu workers/cpu/worker.py workers/jetstream_runtime.py ./
USER aether-cpu
CMD ["python", "worker.py"]
