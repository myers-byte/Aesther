FROM chainguard/wolfi-base:latest@sha256:08fde33c72c0d405d41a7176291e445d12572ce9adc8fe494aa0be6e92f826a5
USER root
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 AETHER_MODEL_ROOT=/models
RUN apk add --no-cache python-3.12 py3.12-pip ca-certificates-bundle libstdc++ libgomp
WORKDIR /app
RUN python3.12 -m pip install --break-system-packages --no-cache-dir nats-py==2.9.0 numpy==1.26.4 onnxruntime==1.20.1 \
    && adduser -D -u 10003 aether-cpu \
    && mkdir -p /models && chown aether-cpu:aether-cpu /models
COPY --chown=aether-cpu:aether-cpu workers/cpu/worker.py workers/jetstream_runtime.py ./
USER aether-cpu
CMD ["python3.12", "worker.py"]
