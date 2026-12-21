# Use the upstream minimal scratch image: no Alpine/BusyBox runtime packages.
# Authentication is mandatory through nats-server.conf; missing NATS_TOKEN
# fails config variable resolution before the server accepts connections.
FROM nats:2.15.4-scratch@sha256:0991889c3f87631b510ecdf0cd0a93cc119bd4107c07f992419a1bd9349c6f7f

COPY --chown=1000:1000 nats-server.conf /etc/nats/nats-server.conf
COPY --chown=1000:1000 data/.keep /data/.keep
USER 1000:1000
