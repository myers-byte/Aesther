# Grafana 13.4.0 security-rebuild from the 2026-12-18 upstream nightly.
# This rebuild is pinned by platform digest; replace with the next stable patched
# Grafana release once it contains the Go and x/net security fixes.
FROM grafana/grafana-image-tags:13.4.0-50190757842-arm64@sha256:0826023f09dd31fac67fa254b03cde517e3ce531fa552af586ba87af3749a94f

USER root
RUN apk update \
    && apk upgrade --no-cache \
    && rm -rf /var/cache/apk/*

USER grafana
