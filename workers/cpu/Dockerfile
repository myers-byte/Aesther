# ONNX Runtime has no musl wheel on PyPI, so numpy and onnxruntime come from
# Alpine's signed repository and run on its matching Python (/usr/bin/python3).
FROM python:3.12-alpine@sha256:3ed2b2d6f92e4b4fce1ae0ea0e6759f05799626387ec288962e947565ab7d3dc
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 AETHER_MODEL_ROOT=/models
WORKDIR /app
RUN apk upgrade --no-cache \
    && apk add --no-cache py3-numpy py3-onnxruntime \
    && python -m pip install --no-cache-dir --target /app/vendor nats-py==2.9.0 \
    && adduser -S -D -u 10003 aether-cpu \
    && mkdir -p /models \
    && chown aether-cpu /models
COPY workers/cpu/worker.py workers/jetstream_runtime.py ./
ENV PYTHONPATH=/app/vendor
USER 10003
CMD ["/usr/bin/python3", "worker.py"]
