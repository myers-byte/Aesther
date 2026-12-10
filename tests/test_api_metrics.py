import threading
from http.server import ThreadingHTTPServer
from urllib.request import urlopen

from aether.api import Handler
from aether.jobs import JobStore


def test_metrics_endpoint_exposes_prometheus_text(tmp_path):
    Handler.store = JobStore(str(tmp_path / "jobs.sqlite3"))
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urlopen(f"http://127.0.0.1:{server.server_port}/metrics", timeout=3) as response:
            body = response.read().decode()
            assert response.status == 200
            assert response.headers["Content-Type"].startswith("text/plain")
            assert "aether_cpu_threads" in body
            assert "aether_kvm_available" in body
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
