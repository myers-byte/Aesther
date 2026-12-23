import pytest

from aether.guardian import Guardian
from aether.timelines import TimelineError


class Guest:
    def __init__(self):
        self.running, self.answers = "running", True

    def status(self):
        return {"status": "running" if self.running else "stopped"}

    def _qmp(self, _):
        return {"status": self.running}

    def guest_agent(self, _):
        return {"available": self.answers}


class Fake:
    """Checkpoints without QEMU. The live test crashes a real kernel instead."""

    def __init__(self, root):
        self.root, self.guest, self.names, self.healed = root, Guest(), [], []
        self.fleet = self

    def get(self, vm_id):
        return self.guest

    def is_branch(self, vm_id):
        return vm_id == "branch"

    def _names(self):
        return list(self.names)

    def checkpoint(self, vm_id, name):
        self.names.append(name)

    def delete_checkpoint(self, name, confirmation):
        self.names.remove(name)

    def heal(self, vm_id, name, kept):
        self.healed.append(name)
        self.names.append(kept)
        self.guest.running, self.guest.answers = "running", True


@pytest.fixture
def scene(tmp_path):
    fake, time = Fake(tmp_path), [1_000_000.0]
    guardian = Guardian(fake, clock=lambda: time[0])
    guardian.guard("web", {"every_s": 100, "keep": 2, "hang_after_s": 20})

    def wait(seconds):
        time[0] += seconds
        guardian.tick()

    return fake, guardian, wait


def test_a_healthy_guest_is_remembered_and_old_moments_are_dropped(scene):
    fake, _, wait = scene
    for _ in range(4):
        wait(100)
    assert fake.names == ["guard-web-1000300", "guard-web-1000400"]


def test_a_crash_goes_back_to_the_newest_moment(scene):
    fake, guardian, wait = scene
    wait(100)
    wait(100)
    fake.guest.running = "guest-panicked"
    wait(5)
    assert fake.healed == ["guard-web-1000200"] and "crash-web-1000205" in fake.names
    assert guardian.overview()["guests"]["web"]["healed"] == 1


def test_a_hang_must_last_and_a_pause_is_not_one(scene):
    fake, _, wait = scene
    wait(100)
    fake.guest.answers = False
    wait(5)
    wait(10)
    assert not fake.healed
    wait(11)
    assert len(fake.healed) == 1
    fake.guest.running = "paused"
    fake.guest.answers = False
    wait(500)
    wait(500)
    assert len(fake.healed) == 1


def test_a_bad_moment_is_skipped_and_it_gives_up_instead_of_looping(scene):
    fake, guardian, wait = scene
    wait(100)
    wait(100)
    for _ in range(3):
        fake.guest.running = "guest-panicked"
        wait(5)
    assert fake.healed == ["guard-web-1000200", "guard-web-1000100"]
    state = guardian.overview()["guests"]["web"]
    assert state["status"] == "gave up" and "no healthy moment" in state["events"][-1]["what"]
    wait(5)
    assert len(fake.healed) == 2


def test_much_later_crashes_may_use_the_newest_moment_again(scene):
    fake, _, wait = scene
    wait(100)
    for _ in range(2):
        fake.guest.running = "guest-panicked"
        wait(90)
    assert len(fake.healed) == 2 and len(set(fake.healed)) == 1


def test_a_guest_still_starting_is_left_alone(scene):
    fake, _, wait = scene
    fake.guest.answers = False
    wait(1000)
    wait(1000)
    assert not fake.healed and not fake.names


@pytest.mark.parametrize("options", [{"every_s": 5}, {"keep": 99}, {"hang_after_s": "60"}, {"other": 1}])
def test_settings_are_checked(scene, options):
    with pytest.raises(TimelineError):
        scene[1].guard("web", options)
    with pytest.raises(TimelineError):
        scene[1].guard("branch", {})
