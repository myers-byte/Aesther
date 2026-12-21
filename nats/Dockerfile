# Use the upstream minimal scratch image: no Alpine/BusyBox runtime packages.
# Authentication is mandatory through nats-server.conf; missing NATS_TOKEN
# fails config variable resolution before the server accepts connections.
FROM chainguard/go:latest-dev@sha256:1c1d3794da25f441e757eedaf8257d54db1913aa2e7e6c8c80a91c2b7440b6f9 AS healthcheck-build
USER root
WORKDIR /src
COPY healthcheck.go .
ARG TARGETARCH
RUN target_arch="${TARGETARCH:-$(go env GOARCH)}" \
    && GO111MODULE=off CGO_ENABLED=0 GOOS=linux GOARCH="${target_arch}" go build -trimpath -ldflags="-s -w" -o /nats-healthcheck healthcheck.go

FROM nats:2.15.4-scratch@sha256:0991889c3f87631b510ecdf0cd0a93cc119bd4107c07f992419a1bd9349c6f7f
COPY --from=healthcheck-build --chown=1000:1000 /nats-healthcheck /nats-healthcheck
HEALTHCHECK --interval=5s --timeout=3s --retries=20 --start-period=5s CMD ["/nats-healthcheck"]

COPY --chown=1000:1000 nats-server.conf /etc/nats/nats-server.conf
COPY --chown=1000:1000 data/.keep /data/.keep
COPY --chown=1000:1000 data/.keep /tmp/.keep
USER 1000:1000
