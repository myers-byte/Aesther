from aether.meta import MetaEngine


class FakeVM:
    def preflight(self):
        return {"qemu": "/usr/bin/qemu", "disk_exists": False, "kvm_available": False}

    def status(self):
        return {"id": "default", "status": "stopped"}


class FakeRuntime:
    def __init__(self, entropy_credit=0):
        self.entropy_credit = entropy_credit

    def status(self):
        return {
            "state": "LIVE",
            "reservoir": {"entropy_credit_bits": self.entropy_credit},
            "security": {"sensor_entropy_credit_bits": self.entropy_credit},
            "energy_harvester": {"status": "NOT_CONNECTED"},
        }


def test_meta_assessment_is_simulation_only():
    result = MetaEngine(FakeVM()).assess()
    assert result["phase"] == "observe-analyse-propose-simulate"
    assert result["simulation"]["executed"] is False
    assert result["simulation"]["host_state_changed"] is False
    assert result["proposals"][0]["action"] == "vm_disk_create"
    assert result["proposals"][0]["policy"]["requires_approval"] is True


def test_meta_reflection_is_bounded_and_reports_subsystem_readiness():
    result = MetaEngine(FakeVM(), FakeRuntime()).assess()
    assert result["reflection"]["bounded"] is True
    assert result["reflection"]["completed_passes"] == 2
    assert result["reflection"]["max_passes"] == 2
    assert result["reflection"]["actuation"] == "disabled"
    assert result["readiness"]["status"] == "NOT_BOOT_READY"
    assert result["stochastica"]["state"] == "LIVE"
    checks = result["reflection"]["passes"][1]["checks"]
    assert next(x for x in checks if x["name"] == "sensor_entropy_credit_zero")["status"] == "PASS"
    assert any(x["code"] == "PHYSICAL_HARVESTER_NOT_CONNECTED" for x in result["findings"])


def test_meta_reflection_flags_entropy_credit_invariant_violation():
    result = MetaEngine(FakeVM(), FakeRuntime(entropy_credit=1)).assess()
    assert any(x["code"] == "STOCHASTICA_ENTROPY_CREDIT_INVARIANT_BROKEN" for x in result["findings"])
    checks = result["reflection"]["passes"][1]["checks"]
    assert next(x for x in checks if x["name"] == "sensor_entropy_credit_zero")["status"] == "FAIL"
