# Keep the upstream NATS server binary and entrypoint, but rebuild the Alpine
# package layer against current security repositories so the runtime does not
# inherit stale base-package fixes from the upstream image build.
FROM nats:2.15.4-alpine3.25@sha256:fa092d225d8f01cf6a2e8dd0cb51f2dc9457a4cabc47996c18eb1c0bd79aa523

USER root
RUN apk update \
    && apk upgrade --no-cache \
    && rm -rf /var/cache/apk/* \
    && addgroup -S -g 1000 nats \
    && adduser -S -D -H -u 1000 -G nats nats \
    && mkdir -p /data \
    && chown -R 1000:1000 /data

USER 1000:1000
