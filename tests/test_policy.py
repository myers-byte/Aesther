from aether.policy import evaluate


def test_read_only_job_is_allowed_without_approval():
    result = evaluate("host_snapshot")
    assert result["allowed"] and not result["requires_approval"]


def test_unknown_action_is_blocked():
    assert not evaluate("arbitrary_shell")["allowed"]


def test_mutation_requires_approval():
    result = evaluate("vm_start")
    assert result["allowed"] and result["requires_approval"] and result["risk"] == "high"
