# Alpine keeps the runtime small and ships fixes that Debian has not released.
FROM python:3.12-alpine@sha256:3ed2b2d6f92e4b4fce1ae0ea0e6759f05799626387ec288962e947565ab7d3dc
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    AETHER_WATCHDOG_EXIT_ON_FAILURE=1 \
    AETHER_WATCHDOG_INTERVAL_S=5 \
    AETHER_WATCHDOG_FAILURE_LIMIT=6 \
    AETHER_HOST=127.0.0.1 \
    AETHER_ALLOW_REMOTE_BIND=0 \
    AETHER_PORT=8787 \
    AETHER_DATA_DIR=/var/lib/aether \
    AETHER_BUILD_DIR=/var/lib/aether/build \
    AETHER_DISK=/var/lib/aether/build/aether-guest.qcow2 \
    AETHER_UI_FILE=/opt/aether/ui/index.html \
    AETHER_STOCHASTICA_DIR=/opt/aether/stochastica
RUN apk upgrade --no-cache && apk add --no-cache qemu-img qemu-system-x86_64
WORKDIR /opt/aether
COPY pyproject.toml README.md ./
COPY src ./src
COPY ui ./ui
COPY stochastica ./stochastica
RUN python -m pip install --no-cache-dir . \
    && adduser -S -D -u 10001 aether \
    && mkdir -p /var/lib/aether \
    && chown -R aether /opt/aether /var/lib/aether
USER 10001
EXPOSE 8787
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=3 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8787/api/health', timeout=3).read()"
CMD ["python", "-m", "aether.api"]
