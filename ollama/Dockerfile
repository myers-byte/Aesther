# Preserve the upstream Ollama runtime and its GPU/CPU entrypoint while
# applying the Ubuntu security update for the bundled shadow/login package.
FROM ollama/ollama:0.40.25@sha256:d77166071334b4e4f1047054cbf9492e444b2d34dcd4b4dea571ef3aeeed896d

RUN apt-get update \
    && apt-get install -y --no-install-recommends --only-upgrade login \
    && useradd --system --uid 10001 --create-home --home-dir /home/ollama ollama \
    && install -d -o ollama -g ollama /home/ollama/.ollama/models \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

ENV HOME=/home/ollama OLLAMA_MODELS=/home/ollama/.ollama/models
USER ollama
