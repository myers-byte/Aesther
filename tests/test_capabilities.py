from aether.capabilities import detect


def test_capability_report_is_explicit():
    d = detect()
    assert isinstance(d["kvm"], bool)
    assert isinstance(d["vfio"], bool)
    assert isinstance(d["supported_arch"], bool)
    assert "architecture" in d
