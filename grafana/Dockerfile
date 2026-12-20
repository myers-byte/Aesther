# Grafana 13.4.0 security-rebuild from the 2026-12-18 upstream nightly.
# This rebuild is pinned by platform digest; replace with the next stable patched
# Grafana release once it contains the Go and x/net security fixes.
FROM grafana/grafana-image-tags:13.4.0-50190757842-amd64@sha256:6ffb89e28c641450ff32dd4dc48dc70513534cb2efb61f8cd65e0dc2ee26e550

USER root
RUN apk update \
    && apk upgrade --no-cache \
    && rm -rf /var/cache/apk/*

USER grafana
