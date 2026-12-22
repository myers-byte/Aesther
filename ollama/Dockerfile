# Use the signed upstream Ollama release archive instead of inheriting the
# stale Ubuntu login/shadow packages from the large upstream container image.
# The release archive includes CPU and accelerator runtime libraries.
FROM chainguard/wolfi-base:latest@sha256:08fde33c72c0d405d41a7176291e445d12572ce9adc8fe494aa0be6e92f826a5
USER root
ARG TARGETARCH
RUN apk add --no-cache ca-certificates-bundle coreutils curl glibc libgcc libgomp libstdc++ busybox zstd \
    && case "$TARGETARCH" in \
         amd64) asset="ollama-linux-amd64.tar.zst"; digest="48dae470e2cf4a5d42d36dcf8a9364facef4bd277bf2a7a5e7518a9991d4ef99" ;; \
         arm64) asset="ollama-linux-arm64.tar.zst"; digest="cdc2e8b70f6550fc42979eafc2dc1b8d1d2ed9343f430660696bb0a81027c373" ;; \
         *) echo "Unsupported Ollama architecture: $TARGETARCH" >&2; exit 64 ;; \
       esac \
    && curl --fail --location --retry 5 --retry-all-errors --retry-delay 2 \
         "https://github.com/ollama/ollama/releases/download/v0.40.25/$asset" \
         --output "/tmp/$asset" \
    && echo "$digest  /tmp/$asset" | sha256sum --check --strict - \
    && zstd -d -c "/tmp/$asset" | busybox tar -xf - -C / \
    && rm -f "/tmp/$asset"
RUN adduser -D -u 10001 ollama \
    && install -d -o ollama -g ollama /home/ollama/.ollama/models
ENV HOME=/home/ollama \
    OLLAMA_MODELS=/home/ollama/.ollama/models \
    OLLAMA_HOST=0.0.0.0:11434 \
    NVIDIA_VISIBLE_DEVICES=all \
    NVIDIA_DRIVER_CAPABILITIES=compute,utility \
    LD_LIBRARY_PATH=/usr/lib/ollama:/usr/local/nvidia/lib:/usr/local/nvidia/lib64
USER ollama
EXPOSE 11434
ENTRYPOINT ["/bin/ollama"]
CMD ["serve"]
