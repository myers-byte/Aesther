# Rebuild the stable Loki v3.7.11 source with patched Go stdlib and x/net.
FROM chainguard/go:latest-dev@sha256:1c1d3794da25f441e757eedaf8257d54db1913aa2e7e6c8c80a91c2b7440b6f9 AS build
USER root
ARG TARGETARCH
RUN apk add --no-cache git ca-certificates-bundle \
    && mkdir -p /out
WORKDIR /src
RUN git init . \
    && git remote add origin https://github.com/grafana/loki.git \
    && git fetch --depth 1 origin 56f8c86a518e652c21f4d13db10e193b729115d8 \
    && git checkout --detach FETCH_HEAD
RUN go mod edit -require=golang.org/x/net@v0.64.0 \
    && CGO_ENABLED=0 GOOS=linux GOARCH=${TARGETARCH} go build -mod=mod -trimpath -buildvcs=false -o /out/loki ./cmd/loki

FROM scratch
COPY --from=build /out/loki /usr/bin/loki
COPY --from=build /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt
COPY --chown=10001:10001 local-config.yaml /etc/loki/local-config.yaml
COPY --chown=10001:10001 data/.keep /loki/.keep
COPY --chown=10001:10001 data/.keep /tmp/.keep
USER 10001:10001
WORKDIR /
EXPOSE 3100
ENTRYPOINT ["/usr/bin/loki"]
CMD ["-config.file=/etc/loki/local-config.yaml"]
