FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 AETHER_MODEL_ROOT=/models
WORKDIR /app
RUN pip install --no-cache-dir nats-py==2.9.0 onnxruntime==1.20.1 numpy==2.1.3 && useradd --system --uid 10004 --create-home aether-gpu && mkdir -p /models && chown aether-gpu:aether-gpu /models
COPY --chown=aether-gpu:aether-gpu worker.py ./
USER aether-gpu
CMD ["python", "worker.py"]
