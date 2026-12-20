FROM python:3.12.16-slim-trixie@sha256:0f59c3b79279cf86522808185036a94dea807d1588f3c954763aeb2b380e15d6
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 AETHER_WATCHDOG_EXIT_ON_FAILURE=1 AETHER_WATCHDOG_INTERVAL_S=5 AETHER_WATCHDOG_FAILURE_LIMIT=6 AETHER_HOST=127.0.0.1 AETHER_ALLOW_REMOTE_BIND=0 AETHER_PORT=8787 AETHER_DATA_DIR=/var/lib/aether AETHER_BUILD_DIR=/var/lib/aether/build AETHER_DISK=/var/lib/aether/build/aether-guest.qcow2 AETHER_UI_FILE=/opt/aether/ui/index.html AETHER_STOCHASTICA_DIR=/opt/aether/stochastica
RUN printf '%s\\n' 'deb https://security.debian.org/debian-security trixie-security main' > /etc/apt/sources.list.d/aether-security.list \\
    && apt-get update && apt-get -y full-upgrade --no-install-recommends && apt-get install -y --no-install-recommends qemu-system-x86 qemu-utils && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/aether
COPY pyproject.toml README.md ./
COPY src ./src
COPY ui ./ui
COPY stochastica ./stochastica
RUN python -m pip install --no-cache-dir .
RUN useradd --system --uid 10001 --create-home aether && mkdir -p /var/lib/aether && chown -R aether:aether /opt/aether /var/lib/aether
USER aether
EXPOSE 8787
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=3 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8787/api/health', timeout=3).read()"
CMD ["python","-m","aether.api"]
