FROM python:3.12.16-slim-trixie@sha256:0f59c3b79279cf86522808185036a94dea807d1588f3c954763aeb2b380e15d6
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 AETHER_MODEL_ROOT=/models
WORKDIR /app
RUN printf '%s\n' 'deb https://security.debian.org/debian-security trixie-security main' > /etc/apt/sources.list.d/aether-security.list \
    && apt-get update && apt-get install -y --no-install-recommends ca-certificates \
    && apt-get -y full-upgrade --no-install-recommends && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir nats-py==2.9.0 numpy==1.26.4 onnxruntime==1.20.1 \
    && useradd --system --uid 10003 --create-home aether-cpu \
    && mkdir -p /models && chown aether-cpu:aether-cpu /models
COPY --chown=aether-cpu:aether-cpu workers/cpu/worker.py workers/jetstream_runtime.py ./
USER aether-cpu
CMD ["python", "worker.py"]
