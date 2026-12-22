# Build a pinned upstream Tempo source revision containing the coherent OpenTelemetry Collector v1.71.0 module family and golang.org/x/net v0.64.0 security updates.
# Keep the upstream Collector module family coherent; do not partially upgrade it.
FROM chainguard/go:latest-dev@sha256:1c1d3794da25f441e757eedaf8257d54db1913aa2e7e6c8c80a91c2b7440b6f9 AS build
USER root
ARG TARGETARCH
RUN apk add --no-cache git ca-certificates-bundle \
    && mkdir -p /out
WORKDIR /src
RUN git init . \
    && git remote add origin https://github.com/grafana/tempo.git \
    && git fetch --depth 1 origin 59b16611ad1ae0574607d883f09cbba99137e210 \
    && git checkout --detach FETCH_HEAD
# Build directly from the upstream security-updated dependency graph.
RUN CGO_ENABLED=0 GOOS=linux GOARCH=${TARGETARCH} go build -mod=readonly -trimpath -buildvcs=false -o /out/tempo ./cmd/tempo

FROM scratch
COPY --from=build /out/tempo /tempo
COPY --from=build /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt
COPY --chown=10001:10001 data/.keep /var/tempo/.keep
COPY --chown=10001:10001 data/.keep /tmp/.keep
USER 10001:10001
WORKDIR /
EXPOSE 3200
ENTRYPOINT ["/tempo"]
CMD ["-config.file=/etc/tempo/tempo.yaml"]
