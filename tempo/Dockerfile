# Rebuild the signed Tempo 3.1.2 source commit with patched Go and x/net.
# Keep all OpenTelemetry Collector modules at the mutually compatible versions
# declared by upstream Tempo; do not partially override that module family.
FROM chainguard/go:latest-dev@sha256:1c1d3794da25f441e757eedaf8257d54db1913aa2e7e6c8c80a91c2b7440b6f9 AS build
USER root
ARG TARGETARCH
RUN apk add --no-cache git ca-certificates-bundle \
    && mkdir -p /out
WORKDIR /src
RUN git init . \
    && git remote add origin https://github.com/grafana/tempo.git \
    && git fetch --depth 1 origin 91520114b4bf77bb168c53c2e9f02ec4f3462035 \
    && git checkout --detach FETCH_HEAD
# Apply the upstream OpenTelemetry Collector gRPC security fix while retaining
# Tempo's other Collector modules and the independently patched x/net version.
RUN go get go.opentelemetry.io/collector/config/configgrpc@v1.71.0 \
    && go mod edit -require=golang.org/x/net@v0.64.0 \
    && CGO_ENABLED=0 GOOS=linux GOARCH=${TARGETARCH} go build -mod=mod -trimpath -buildvcs=false -o /out/tempo ./cmd/tempo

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
