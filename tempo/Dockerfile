# Rebuild Tempo v3.1.2 with the patched Go standard library and x/net.
# Keep the upstream OpenTelemetry module graph aligned with the tagged source.
FROM golang:1.27.5-alpine3.25@sha256:8a75a689dd0c842764e6df05ff6d8a06fd2c2824f3668352f747bef28e6b39fa AS build
ARG TARGETARCH
RUN apk add --no-cache git \
    && mkdir -p /out
WORKDIR /src
RUN git init . \
    && git remote add origin https://github.com/grafana/tempo.git \
    && git fetch --depth 1 origin 91520114b4bf77bb168c53c2e9f02ec4f3462035 \
    && git checkout --detach FETCH_HEAD
RUN go mod edit \
      -require=golang.org/x/net@v0.64.0 \
      -require=go.opentelemetry.io/collector/config/configgrpc@v1.71.0 \
      -require=go.opentelemetry.io/collector/config/confighttp@v1.71.0 \
      -require=go.opentelemetry.io/collector/confmap/xconfmap@v0.165.0 \
    && CGO_ENABLED=0 GOOS=linux GOARCH=${TARGETARCH} go build -mod=mod -trimpath -buildvcs=false -o /out/tempo ./cmd/tempo

FROM grafana/tempo:3.1.2@sha256:9864b014568ad47fb5e8aab0a7b177c93fd4c0de73d80b2d7375a17cf0b0a731
COPY --from=build /out/tempo /tempo
USER 10001:10001
