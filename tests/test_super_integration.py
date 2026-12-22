import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from super_integration import SUPER, Budget, Capability, Right


def _pid_starttime(pid):
    stat = Path(f"/proc/{pid}/stat").read_text()
    return stat[stat.rfind(")") + 2 :].split()[19]


def _armed_test_runtime(tmp_path):
    # Tests may exercise synthetic kernel semantics, but must not represent
    # these fixtures as proof of host syscall isolation.
    s = SUPER(
        state_dir=tmp_path / "super",
        write_audit=lambda: True,
        isolation_verifier=lambda: True,
        budget=Budget(rss_mb=1024, cpu_pct=100, sample_interval=0.001),
    )
    s.soak_passed = True
    s._soak_started_at = time.monotonic() - 86400
    s._soak_completed_at = time.monotonic()
    s.arm()
    admin = Capability.mint([Right.ADMIN, Right.MEM, Right.TIME, Right.FORK], "*")
    r1 = s.kernel.create_realm(admin, [Right.MEM, Right.TIME, Right.FORK])
    s.chain.append(r1.id, None, "root")
    return s, r1


def test_step0_observer_samples_and_fails_closed_without_external_write_audit(tmp_path):
    s = SUPER(state_dir=tmp_path / "super", budget=Budget(sample_interval=0.001))
    status = s.boot_observer(soak_seconds=0.003, sample_interval=0.001)
    assert status["mode"] == "halted"
    assert s.soak_passed is False
    assert any("filesystem write confinement" in x for x in s.observer.violations)
    assert (tmp_path / "super" / "status.json").exists()
    s.shutdown()
    assert not (tmp_path / "super").exists()


def test_step0_short_soak_never_authorizes_arm(tmp_path):
    s = SUPER(
        state_dir=tmp_path / "short-soak",
        write_audit=lambda: True,
        budget=Budget(rss_mb=1024, cpu_pct=1000, sample_interval=0.005),
    )
    status = s.boot_observer(soak_seconds=0.015, sample_interval=0.005)
    assert status["mode"] == "observer"
    assert s.soak_passed is False
    with pytest.raises(PermissionError, match="24h"):
        s.arm()
    s.shutdown()


def test_step1_uncapped_alloc_denied_and_replay_matches_live_hash(tmp_path):
    s, r1 = _armed_test_runtime(tmp_path)
    pid = s.kernel.alloc(r1, 32)
    s.kernel.write(r1, pid, 0, b"super-safe")
    with pytest.raises(PermissionError):
        s.kernel.alloc(r1, 16, scope="uncapped")
    with pytest.raises(PermissionError):
        r1.capability.derive([Right.MEM], "*")
    assert s.kernel.journal.verify()
    assert s.kernel.journal.replay() == s.kernel.live_state_hash()


def test_step2_fork_provenance_and_common_ancestor(tmp_path):
    s, r1 = _armed_test_runtime(tmp_path)
    pid = s.kernel.alloc(r1, 8)
    s.kernel.write(r1, pid, 0, b"ancestor")
    r2 = s.realms.fork(r1)
    assert r2.provenance[-1] == r1.state_hash()
    assert s.chain.verify(r1.id) is True
    assert s.chain.verify(r2.id) is True
    assert s.chain.common_ancestor(r1.id, r2.id) == s.chain.heads[r1.id]


def test_step3_time_market_returns_pool_and_does_not_change_wall_clock(tmp_path):
    s, r1 = _armed_test_runtime(tmp_path)
    r2 = s.realms.fork(r1)
    prior = s.market.pool
    wall_offset_before = time.time_ns() - time.monotonic_ns()
    s.market.donate(r1, 100)
    s.market.bid(r2, 100, priority=5)
    grants = s.market.clear()
    wall_offset_after = time.time_ns() - time.monotonic_ns()
    assert grants == [(r2.id, 100)]
    assert s.market.pool == prior
    assert abs(wall_offset_after - wall_offset_before) < 50_000_000
    assert s.kernel.clock == 0.0


def test_step4_kill_switch_exits_and_clears_only_super_state(tmp_path, monkeypatch):
    state = tmp_path / "super"
    sentinel = tmp_path / "host-sentinel"
    sentinel.write_text("untouched")
    pid1_before = _pid_starttime(1) if Path("/proc/1/stat").exists() else None
    unrelated = subprocess.Popen([sys.executable, "-B", "-c", "import time; time.sleep(20)"])
    s = SUPER(state_dir=state, write_audit=lambda: True)
    monkeypatch.setenv("SUPER_KILL", "1")
    result = s.check_kill_switch()
    assert result == {"mode": "halted", "state_dir_cleared": True}
    assert sentinel.read_text() == "untouched"
    assert os.getpid() > 1
    assert unrelated.poll() is None
    if pid1_before is not None:
        assert _pid_starttime(1) == pid1_before
    unrelated.terminate()
    unrelated.wait(timeout=5)
    assert not state.exists()


def test_arm_fails_closed_without_soak_and_isolation_verifier(tmp_path):
    s = SUPER(state_dir=tmp_path / "super", write_audit=lambda: True)
    with pytest.raises(PermissionError, match="soak"):
        s.arm()
    s.soak_passed = True
    s._soak_started_at = time.monotonic() - 86400
    s._soak_completed_at = time.monotonic()
    with pytest.raises(PermissionError, match="isolation"):
        s.arm()


def test_shutdown_preserves_unowned_files_inside_state_directory(tmp_path):
    state = tmp_path / "super"
    s = SUPER(state_dir=state, write_audit=lambda: True, budget=Budget(rss_mb=1024, cpu_pct=100, sample_interval=0.001))
    foreign = state / "operator-owned.txt"
    foreign.write_text("preserve me", encoding="utf-8")
    result = s.shutdown()
    assert result["state_dir_cleared"] is False
    assert foreign.read_text(encoding="utf-8") == "preserve me"
    assert not (state / "super.pid").exists()
    assert not (state / ".super-owner").exists()


def test_constructor_refuses_to_claim_nonempty_unowned_state_directory(tmp_path):
    state = tmp_path / "preexisting"
    state.mkdir()
    foreign = state / "do-not-delete.txt"
    foreign.write_text("preserve me", encoding="utf-8")
    with pytest.raises(RuntimeError, match="not empty"):
        SUPER(state_dir=state, write_audit=lambda: True)
    assert foreign.read_text(encoding="utf-8") == "preserve me"


def test_provenance_verification_rejects_mutated_node_and_common_ancestor(tmp_path):
    s, r1 = _armed_test_runtime(tmp_path)
    child = s.realms.fork(r1)
    assert s.chain.verify(r1.id)
    assert s.chain.verify(child.id)
    shared = s.chain.common_ancestor(r1.id, child.id)
    assert shared == s.chain.heads[r1.id]

    child_head = s.chain.heads[child.id]
    s.chain.nodes[child_head]["kind"] = "tampered"
    assert s.chain.verify(child.id) is False
    assert s.chain.common_ancestor(r1.id, child.id) is None
    s.shutdown()


def test_provenance_verification_rejects_missing_parent(tmp_path):
    s, r1 = _armed_test_runtime(tmp_path)
    head = s.chain.heads[r1.id]
    s.chain.nodes[head]["parent"] = "f" * 64
    assert s.chain.verify(r1.id) is False
    s.shutdown()


def test_rollback_rejects_live_and_dangling_pidfile_symlinks_before_reading(tmp_path):
    repo_root = Path(__file__).resolve().parents[1]
    rollback = repo_root / "scripts" / "super-rollback.py"
    external_pid = tmp_path / "external-pid"
    external_pid.write_text(str(os.getpid()), encoding="ascii")

    for name, target in (("live", external_pid), ("dangling", tmp_path / "missing-target")):
        state = tmp_path / ("state-" + name)
        state.mkdir()
        (state / ".super-owner").write_text("owned", encoding="utf-8")
        (state / "super.pid").symlink_to(target)
        env = os.environ.copy()
        env["SUPER_STATE_DIR"] = str(state)
        result = subprocess.run(
            [sys.executable, str(rollback)],
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )
        assert result.returncode != 0
        assert "SUPER PID file is a symlink" in result.stderr
        assert (state / "super.pid").is_symlink()
        assert (state / ".super-owner").exists()
