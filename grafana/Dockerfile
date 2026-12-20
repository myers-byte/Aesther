# Keep the upstream Grafana release and bundled plugins; refresh the Alpine
# package layer independently so fixed BusyBox and system packages are present.
FROM grafana/grafana:13.4.0@sha256:0dcf4655bb133fe9f477dadc16c89b28d3da234b4598221ea693c391ac0d68b2

USER root
RUN apk update \
    && apk upgrade --no-cache \
    && rm -rf /var/cache/apk/*

USER grafana
