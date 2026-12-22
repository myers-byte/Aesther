import json
import socket
import threading

from aether.vm import VMManager


def serve_qmp(path):
    path.unlink(missing_ok=True)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(path))
    server.listen(1)

    def run():
        try:
            conn, _ = server.accept()
            with conn:
                conn.sendall(b'{"QMP":{"version":{},"capabilities":[]}}\r\n')
                stream = conn.makefile("rb")
                caps = json.loads(stream.readline())
                assert caps["execute"] == "qmp_capabilities"
                conn.sendall(b'{"return":{}}\r\n')
                command = json.loads(stream.readline())
                conn.sendall(json.dumps({"return": {"accepted": command["execute"]}}).encode() + b"\r\n")
        finally:
            server.close()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


def test_pause_and_resume_use_qmp_commands(tmp_path):
    vm = VMManager(tmp_path / "vms", tmp_path / "guest.qcow2")
    qmp = vm.vm_dir / "default.qmp"
    vm._write({"id": "default", "status": "running", "pid": None, "disk": str(vm.disk), "qmp_socket": str(qmp)})
    thread = serve_qmp(qmp)
    paused = vm.pause()
    thread.join(timeout=2)
    assert paused["status"] == "paused" and paused["paused"] is True

    thread = serve_qmp(qmp)
    resumed = vm.resume()
    thread.join(timeout=2)
    assert resumed["status"] == "running" and resumed["paused"] is False
