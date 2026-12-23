import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from aether import observe
from aether.observe import Counters, ObserveError, fence_group, summarise

REQUIRED = os.environ.get("AETHER_TEST_BPF") == "1"


def usable():
    try:
        Counters().close()
        return True
    except (OSError, ObserveError):
        if REQUIRED:
            raise
        return False


needs_bpf = pytest.mark.skipif(not usable(), reason="this computer does not allow eBPF here")


@needs_bpf
def test_ebpf_counts_a_known_number_of_system_calls():
    code = "import os,sys; sys.stdin.read(1); [os.getppid() for _ in range(50000)]; sys.stdin.read(1)"
    child = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE)
    try:
        time.sleep(0.5)
        with Counters() as counters:
            child.stdin.write(b"x")
            child.stdin.flush()
            time.sleep(1.5)
            count = counters.read("system_calls")[child.pid]
            assert 50000 <= count < 50200
            assert counters.read("switches")
        child.stdin.write(b"x")
        child.stdin.flush()
    finally:
        child.communicate()


@needs_bpf
def test_the_fence_cuts_a_group_off_the_network_and_can_be_lifted():
    group = Path("/sys/fs/cgroup") / f"aether-test-{os.getpid()}"
    group.mkdir()
    listener = socket.create_server(("127.0.0.1", 0))
    code = f"import socket; socket.create_connection(('127.0.0.1', {listener.getsockname()[1]}), 2)"

    def connects():
        join = f'echo $$ > {group}/cgroup.procs; exec {sys.executable} -c "{code}"'
        return subprocess.run(["sh", "-c", join], capture_output=True).returncode == 0

    try:
        assert connects()
        assert fence_group(group, True)["fenced"] and fence_group(group, True)["fenced"]
        assert not connects()
        assert not fence_group(group, False)["fenced"]
        assert connects()
    finally:
        listener.close()
        group.rmdir()


@needs_bpf
def test_a_bad_program_is_refused_by_the_verifier():
    with pytest.raises(ObserveError, match="refused"):
        observe._load(observe.TRACEPOINT, observe._op(0x95))  # exits without setting a result


def test_latency_summary_reports_the_worst_case():
    text = """
     <idle>-0  [001] d.h1. 105.1: #1 context    irq timer_latency       932 ns
      <...>-9  [001] ..... 105.1: #1 context thread timer_latency     11700 ns
      <...>-9  [001] ..... 105.2: #2 context thread timer_latency     81000 ns
    """
    samples = {"irq": [], "thread": []}
    for kind, value in observe.SAMPLE.findall(text):
        samples[kind].append(int(value))
    result = summarise(samples, budget_us=80)
    assert result["thread"]["worst"] == 81.0 and result["thread"]["samples"] == 2
    assert result["within_budget"] is False
    assert summarise(samples, budget_us=81)["within_budget"] is True
    assert summarise({"irq": [], "thread": []}, 100)["within_budget"] is False
