# Rebuild the signed Tempo 3.1.2 source commit with patched Go and x/net.
# Keep all OpenTelemetry Collector modules at the mutually compatible versions
# declared by upstream Tempo; do not partially override that module family.
FROM chainguard/go:latest-dev@sha256:1c1d3794da25f441e757eedaf8257d54db1913aa2e7e6c8c80a91c2b7440b6f9 AS build
USER root
ARG TARGETARCH
RUN apk add --no-cache git \
    && mkdir -p /out
WORKDIR /src
RUN git init . \
    && git remote add origin https://github.com/grafana/tempo.git \
    && git fetch --depth 1 origin 91520114b4bf77bb168c53c2e9f02ec4f3462035 \
    && git checkout --detach FETCH_HEAD
# Keep the Collector module family at the versions declared by Tempo 3.1.2.
# Updating only x/net avoids a partial Collector upgrade that breaks APIs.
RUN go mod edit \
      -require=golang.org/x/net@v0.64.0 \
    && CGO_ENABLED=0 GOOS=linux GOARCH=${TARGETARCH} go build -mod=mod -trimpath -buildvcs=false -o /out/tempo ./cmd/tempo

FROM grafana/tempo:3.1.2@sha256:9864b014568ad47fb5e8aab0a7b177c93fd4c0de73d80b2d7375a17cf0b0a731
COPY --from=build /out/tempo /tempo
USER 10001:10001
