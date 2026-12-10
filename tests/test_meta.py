from aether.meta import MetaEngine
class FakeVM:
    def preflight(self):
        return {"qemu":"/usr/bin/qemu","disk_exists":False,"kvm_available":False}
    def status(self):
        return {"id":"default","status":"stopped"}
def test_meta_assessment_is_simulation_only():
    result=MetaEngine(FakeVM()).assess()
    assert result["phase"]=="observe-analyse-propose-simulate"
    assert result["simulation"]["executed"] is False
    assert result["simulation"]["host_state_changed"] is False
    assert result["proposals"][0]["action"]=="vm_disk_create"
    assert result["proposals"][0]["policy"]["requires_approval"] is True
