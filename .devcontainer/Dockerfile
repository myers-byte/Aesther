# Keep the developer environment on the same continuously patched Wolfi base
# as the production Python services; install the required VM toolchain explicitly.
FROM chainguard/wolfi-base:latest@sha256:08fde33c72c0d405d41a7176291e445d12572ce9adc8fe494aa0be6e92f826a5
USER root
RUN apk add --no-cache \
    bash \
    ca-certificates-bundle \
    curl \
    git \
    make \
    openssh-client \
    python-3.12 \
    py3.12-pip \
    qemu-system-x86_64 \
    qemu-utils \
    sudo \
    busybox \
    gzip \
    && addgroup -g 1000 vscode \
    && adduser -D -u 1000 -G vscode -s /bin/bash vscode \
    && mkdir -p /etc/sudoers.d \
    && printf 'vscode ALL=(ALL) NOPASSWD: ALL\n' > /etc/sudoers.d/vscode \
    && chmod 0440 /etc/sudoers.d/vscode \
    && mkdir -p /workspaces \
    && chown -R vscode:vscode /workspaces
USER vscode
WORKDIR /workspaces
