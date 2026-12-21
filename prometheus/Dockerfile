# Rebuild Prometheus v3.17.0 with the patched Go standard library and x/net.
# The UI assets are built from the tagged source before embedding in the binary.
FROM chainguard/go:latest-dev@sha256:1c1d3794da25f441e757eedaf8257d54db1913aa2e7e6c8c80a91c2b7440b6f9 AS build
USER root
ARG TARGETARCH
RUN apk add --no-cache git make bash gzip nodejs npm \
    && mkdir -p /out \
    && npm install --global pnpm@10.26.0 \
    && test "$(pnpm --version)" = "10.26.0"
WORKDIR /src
RUN git init . \
    && git remote add origin https://github.com/prometheus/prometheus.git \
    && git fetch --depth 1 origin 09044a3c117f4690a75518ae0ef591a9c7181939 \
    && git checkout --detach FETCH_HEAD
RUN go mod edit -require=golang.org/x/net@v0.64.0 \
    && make assets-compress \
    && CGO_ENABLED=0 GOOS=linux GOARCH=${TARGETARCH} go build -tags builtinassets -trimpath -buildvcs=false -o /out/prometheus ./cmd/prometheus \
    && CGO_ENABLED=0 GOOS=linux GOARCH=${TARGETARCH} go build -trimpath -buildvcs=false -o /out/promtool ./cmd/promtool

FROM prom/prometheus:v3.17.0-distroless@sha256:da69494562e9fa47571082e3f58f1441f39c5056095f374105ba71480a32245e
COPY --from=build /out/prometheus /bin/prometheus
COPY --from=build /out/promtool /bin/promtool
USER nobody
