import pytest
from aether.security import require_loopback
def test_loopback_allowed():
    require_loopback("127.0.0.1"); require_loopback("localhost")
def test_remote_bind_rejected():
    with pytest.raises(RuntimeError): require_loopback("0.0.0.0")
