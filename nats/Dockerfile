# Use the upstream minimal scratch image: no Alpine/BusyBox runtime packages.
# Authentication is mandatory through nats-server.conf; missing NATS_TOKEN
# fails config variable resolution before the server accepts connections.
FROM --platform=$BUILDPLATFORM golang:1.27.5-alpine3.25@sha256:8a75a689dd0c842764e6df05ff6d8a06fd2c2824f3668352f747bef28e6b39fa AS healthcheck-build
WORKDIR /src
COPY healthcheck.go .
ARG TARGETARCH
RUN GO111MODULE=off CGO_ENABLED=0 GOOS=linux GOARCH=${TARGETARCH} go build -trimpath -ldflags="-s -w" -o /nats-healthcheck healthcheck.go

FROM nats:2.15.4-scratch@sha256:0991889c3f87631b510ecdf0cd0a93cc119bd4107c07f992419a1bd9349c6f7f
COPY --from=healthcheck-build --chown=1000:1000 /nats-healthcheck /nats-healthcheck
HEALTHCHECK --interval=5s --timeout=3s --retries=20 --start-period=5s CMD ["/nats-healthcheck"]

COPY --chown=1000:1000 nats-server.conf /etc/nats/nats-server.conf
COPY --chown=1000:1000 data/.keep /data/.keep
USER 1000:1000
