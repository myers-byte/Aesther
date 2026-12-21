FROM python:3.12.16-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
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
