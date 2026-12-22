# Keep the signed upstream release, refresh Alpine packages, and remove the
# bundled data sources this stack does not provision. Only Prometheus and Tempo
# are configured in observability/grafana-datasources.yaml.
FROM grafana/grafana:13.4.1@sha256:5733544633c2af3000acf7cb689848aaa9a87f8562d15e3f27b3f0f1341263a7

# Without this, Grafana downloads the removed plugins again at start-up.
ENV GF_PLUGINS_PREINSTALL_DISABLED=true
USER root
RUN apk upgrade --no-cache \
    && cd /usr/share/grafana/data/plugins-bundled \
    && find . -mindepth 1 -maxdepth 1 ! -name prometheus ! -name tempo -exec rm -rf {} +
USER grafana
