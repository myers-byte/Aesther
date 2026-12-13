import json
import socket
import threading

import pytest

from aether.guest_agent import GuestAgentClient, GuestAgentError


def test_guest_agent_client_sends_allowlisted_read_only_request(tmp_path):
    path = tmp_path / "qga.sock"
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(path))
    server.listen(1)
    observed = []

    def serve():
        connection, _ = server.accept()
        with connection:
            stream = connection.makefile("rb")
            observed.append(json.loads(stream.readline()))
            connection.sendall(b'{"return":{"version":"8.2.0"}}\n')
        server.close()

    thread = threading.Thread(target=serve)
    thread.start()
    result = GuestAgentClient(path).request("guest-info")
    thread.join(timeout=3)
    assert not thread.is_alive()
    assert observed == [{"execute": "guest-info"}]
    assert result == {"available": True, "command": "guest-info", "result": {"version": "8.2.0"}}


@pytest.mark.parametrize("command", ["guest-exec", "guest-shutdown", "guest-fsfreeze-freeze", "", None, []])
def test_guest_agent_rejects_non_allowlisted_commands(tmp_path, command):
    with pytest.raises(GuestAgentError, match="read-only allowlist"):
        GuestAgentClient(tmp_path / "missing.sock").request(command)


def test_guest_agent_reports_missing_socket_without_hanging(tmp_path):
    result_error = None
    try:
        GuestAgentClient(tmp_path / "missing.sock", timeout=0.2).request("guest-ping")
    except GuestAgentError as error:
        result_error = str(error)
    assert result_error and "unavailable" in result_error
