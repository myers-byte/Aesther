FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 AETHER_HOST=0.0.0.0 AETHER_PORT=8787
WORKDIR /opt/aether
COPY pyproject.toml README.md ./
COPY src ./src
COPY ui ./ui
RUN pip install --no-cache-dir .
RUN useradd --system --uid 10001 --create-home aether && mkdir -p /var/lib/aether && chown -R aether:aether /opt/aether /var/lib/aether
USER aether
EXPOSE 8787
CMD ["python", "-m", "aether.api"]
