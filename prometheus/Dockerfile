# Rebuild Prometheus v3.17.0 with the patched Go standard library and x/net.
# The UI assets are built from the tagged source before embedding in the binary.
FROM golang:1.27.5-alpine3.25@sha256:8a75a689dd0c842764e6df05ff6d8a06fd2c2824f3668352f747bef28e6b39fa AS build
ARG TARGETARCH
RUN apk add --no-cache git \
    && mkdir -p /out make bash gzip nodejs npm \
    && npm install --global pnpm@10.25.0
WORKDIR /src
RUN git init . \
    && git remote add origin https://github.com/prometheus/prometheus.git \
    && git fetch --depth 1 origin 09044a3c117f4690a75518ae0ef591a9c7181939 \
    && git checkout --detach FETCH_HEAD
RUN sed -i "/^allowBuilds:/a\\  '@parcel/watcher@2.5.6': true" web/ui/pnpm-workspace.yaml \
    && sed -i "/^allowBuilds:/a\\  'core-js@3.49.0': true" web/ui/pnpm-workspace.yaml \
    && sed -i "/^allowBuilds:/a\\  'core-js-pure@3.49.0': true" web/ui/pnpm-workspace.yaml \
    && go mod edit -require=golang.org/x/net@v0.64.0 \
    && make assets-compress \
    && CGO_ENABLED=0 GOOS=linux GOARCH=${TARGETARCH} go build -tags builtinassets -trimpath -buildvcs=false -o /out/prometheus ./cmd/prometheus \
    && CGO_ENABLED=0 GOOS=linux GOARCH=${TARGETARCH} go build -trimpath -buildvcs=false -o /out/promtool ./cmd/promtool

FROM prom/prometheus:v3.17.0-distroless@sha256:da69494562e9fa47571082e3f58f1441f39c5056095f374105ba71480a32245e
COPY --from=build /out/prometheus /bin/prometheus
COPY --from=build /out/promtool /bin/promtool
