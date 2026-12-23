"""Watch this machine from inside its kernel, and act there: eBPF counters, a guest network fence, and delay tests.

These need root, so they are ``sudo aether`` commands and not part of the service.
The eBPF programs are assembled here and checked by the kernel's verifier; no
compiler or library is needed.
"""

import ctypes
import fcntl
import os
import platform
import re
import struct
import time
from pathlib import Path

CGROUPS = Path("/sys/fs/cgroup")
TRACING = Path("/sys/kernel/tracing")
CALLS = {"x86_64": (321, 298), "aarch64": (280, 241)}
MAP_CREATE, MAP_LOOKUP, MAP_NEXT, PROG_LOAD, PROG_ATTACH, PROG_DETACH, PROG_QUERY = 0, 1, 4, 5, 8, 9, 16
TRACEPOINT, CGROUP_SKB, EGRESS = 5, 8, 1
MAX_PROCESSES = 16384
EVENTS = {"system_calls": "raw_syscalls/sys_enter", "switches": "sched/sched_switch"}
_libc = ctypes.CDLL(None, use_errno=True)


class ObserveError(RuntimeError):
    pass


def _syscall(which, *args):
    numbers = CALLS.get(platform.machine())
    if numbers is None:
        raise ObserveError("eBPF is supported on x86_64 and arm64")
    result = _libc.syscall(ctypes.c_long(numbers[which]), *args)
    if result < 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))
    return result


def _bpf(command, attributes):
    data = ctypes.create_string_buffer(attributes.ljust(128, b"\0"), 128)
    return _syscall(0, ctypes.c_int(command), data, ctypes.c_uint(128))


def _op(code, to=0, source=0, offset=0, value=0):
    return struct.pack("<BBhi", code, source << 4 | to, offset, value)


def _load(kind, program):
    log, licence = ctypes.create_string_buffer(65536), ctypes.create_string_buffer(b"GPL")
    code = ctypes.create_string_buffer(program, len(program))
    where = [ctypes.addressof(item) for item in (code, licence, log)]
    attributes = struct.pack("<IIQQIIQ", kind, len(program) // 8, where[0], where[1], 1, len(log), where[2])
    try:
        return _bpf(PROG_LOAD, attributes)
    except OSError as error:
        detail = log.value.decode(errors="replace").strip()[-300:]
        raise ObserveError(f"the kernel refused an eBPF program: {error.strerror} {detail}".strip()) from error


def _counter(table):
    """Add one to ``table[process]`` each time the program runs."""
    load_table = _op(0x18, 1, 1, 0, table) + _op(0)
    key = _op(0xBF, 2, 10) + _op(0x07, 2, 0, 0, -4)
    return b"".join(
        (
            _op(0x85, value=14),  # r0 = bpf_get_current_pid_tgid()
            _op(0x77, 0, value=32),  # the process is the upper half
            _op(0x63, 10, 0, -4),
            key + load_table,
            _op(0x85, value=1),  # r0 = lookup
            _op(0x15, 0, offset=3),  # not there yet: skip to the insert
            _op(0xB7, 1, value=1),
            _op(0xDB, 0, 1),  # atomic add
            _op(0x05, offset=9),
            _op(0x7A, 10, offset=-16, value=1),
            key,
            _op(0xBF, 3, 10) + _op(0x07, 3, value=-16),
            load_table,
            _op(0xB7, 4),
            _op(0x85, value=2),  # update
            _op(0xB7, 0),
            _op(0x95),
        )
    )


def expand(text):
    """``0-2,5`` becomes ``[0, 1, 2, 5]``."""
    ends = [part.split("-") for part in text.strip().split(",") if part]
    return [cpu for part in ends for cpu in range(int(part[0]), int(part[-1]) + 1)]


def tracing():
    if not (TRACING / "events").is_dir():
        if os.geteuid():
            raise ObserveError("this needs root")
        _libc.mount(b"tracefs", str(TRACING).encode(), b"tracefs", 0, None)
    if not (TRACING / "events").is_dir():
        raise ObserveError("this kernel has no tracing support")
    return TRACING


class Counters:
    """Count kernel events for every process, on every CPU, while the object is open."""

    def __init__(self):
        self.files, self.tables = [], {}
        try:
            for name, event in EVENTS.items():
                number = int((tracing() / "events" / event / "id").read_text())
                table = _bpf(MAP_CREATE, struct.pack("<IIIII", 1, 4, 8, MAX_PROCESSES, 0))
                self.files.append(table)
                self.tables[name] = table
                program = _load(TRACEPOINT, _counter(table))
                self.files.append(program)
                for cpu in expand(Path("/sys/devices/system/cpu/online").read_text()):
                    settings = struct.pack("<IIQQQQQ", 2, 128, number, 1, 0, 0, 0).ljust(128, b"\0")
                    probe = _syscall(1, ctypes.create_string_buffer(settings, 128), -1, cpu, -1, ctypes.c_ulong(8))
                    self.files.append(probe)
                    fcntl.ioctl(probe, 0x40042408, program)  # attach the program
                    fcntl.ioctl(probe, 0x2400, 0)  # start
        except FileNotFoundError as error:
            self.close()
            raise ObserveError(f"this kernel does not offer {error.filename}") from None
        except BaseException:
            self.close()
            raise

    def read(self, name):
        table, found = self.tables[name], {}
        key, value = ctypes.create_string_buffer(4), ctypes.create_string_buffer(8)
        previous = 0
        for _ in range(MAX_PROCESSES * 2):
            try:
                _bpf(MAP_NEXT, struct.pack("<IIQQ", table, 0, previous, ctypes.addressof(key)))
                _bpf(MAP_LOOKUP, struct.pack("<IIQQ", table, 0, ctypes.addressof(key), ctypes.addressof(value)))
            except FileNotFoundError:
                break
            found[int.from_bytes(key.raw, "little")] = int.from_bytes(value.raw, "little")
            previous = ctypes.addressof(key)
        return found

    def close(self):
        for item in reversed(self.files):
            os.close(item)
        self.files = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def _name(pid):
    try:
        return Path(f"/proc/{pid}/comm").read_text().strip()
    except OSError:
        return "kernel idle" if pid == 0 else "ended"


def watch(seconds=5.0, top=15):
    """The processes asking most of the kernel, per second."""
    if not 0.1 <= seconds <= 3600 or not 1 <= top <= 1000:
        raise ValueError("seconds must be 0.1 to 3600 and top 1 to 1000")
    with Counters() as counters:
        begun = time.monotonic()
        time.sleep(seconds)
        counts = {name: counters.read(name) for name in counters.tables}
        spent = time.monotonic() - begun
    busiest = sorted(counts["system_calls"], key=counts["system_calls"].get, reverse=True)[:top]
    return {
        "seconds": round(spent, 2),
        "processes": [
            {
                "pid": pid,
                "name": _name(pid),
                **{key: round(item.get(pid, 0) / spent, 1) for key, item in counts.items()},
            }
            for pid in busiest
        ],
    }


# --- the network fence ------------------------------------------------------


def fence_group(group, on):
    """Drop every IP packet leaving a control group, in the kernel. Survives this command; ends with the group."""
    folder = os.open(group, os.O_RDONLY | os.O_DIRECTORY)
    try:
        if on and not fenced(group):
            program = _load(CGROUP_SKB, _op(0xB7, 0) + _op(0x95))
            try:
                _bpf(PROG_ATTACH, struct.pack("<IIII", folder, program, EGRESS, 0))
            finally:
                os.close(program)
        elif not on and fenced(group):
            _bpf(PROG_DETACH, struct.pack("<IIII", folder, 0, EGRESS, 0))
    finally:
        os.close(folder)
    return {"group": str(group), "fenced": fenced(group)}


def fenced(group):
    folder = os.open(group, os.O_RDONLY | os.O_DIRECTORY)
    numbers = (ctypes.c_uint32 * 8)()
    data = ctypes.create_string_buffer(
        struct.pack("<IIIIQI", folder, EGRESS, 0, 0, ctypes.addressof(numbers), 8).ljust(128, b"\0"), 128
    )
    try:
        _syscall(0, ctypes.c_int(PROG_QUERY), data, ctypes.c_uint(128))
    finally:
        os.close(folder)
    return struct.unpack_from("<I", data.raw, 24)[0] > 0


def guest_group(name, pid):
    """The control group holding one guest, made if the guest still shares the service's."""
    line = Path(f"/proc/{pid}/cgroup").read_text().strip().splitlines()[-1]
    group = CGROUPS / line.split("::", 1)[-1].lstrip("/")
    if group.name == f"guest-{name}":
        return group
    if group.name != "supervisor":
        raise ObserveError("this guest was not started by the installed service")
    group = group.parent / f"guest-{name}"
    group.mkdir(exist_ok=True)
    (group / "cgroup.procs").write_text(str(pid))
    return group


# --- real-time delays --------------------------------------------------------

SAMPLE = re.compile(r"context\s+(irq|thread)\s+timer_latency\s+(\d+) ns")


def summarise(samples, budget_us=None):
    """Percentiles in microseconds. A budget passes only if the worst sample is inside it."""
    result = {}
    for kind, values in samples.items():
        ordered = sorted(values)
        if ordered:
            at = {
                name: ordered[min(len(ordered) - 1, int(len(ordered) * part))]
                for name, part in (("p50", 0.5), ("p99", 0.99), ("p99_99", 0.9999))
            }
            result[kind] = {"samples": len(ordered), **{name: round(value / 1000, 1) for name, value in at.items()}}
            result[kind]["worst"] = round(ordered[-1] / 1000, 1)
    if budget_us is not None:
        result["within_budget"] = bool(samples.get("thread")) and max(samples["thread"]) <= budget_us * 1000
    return result


def latency(seconds=10.0, budget_us=None, period_us=1000):
    """How late the kernel wakes a real-time task, measured by the kernel's own timerlat tracer."""
    if not 1 <= seconds <= 86400:
        raise ValueError("seconds must be 1 to 86400")
    root = tracing()
    if "timerlat" not in (root / "available_tracers").read_text().split():
        raise ObserveError("this kernel was built without the timerlat tracer")
    folder = root / "instances" / "aether-latency"
    folder.mkdir(exist_ok=True)
    samples = {"irq": [], "thread": []}
    try:
        (root / "osnoise" / "timerlat_period_us").write_text(str(period_us))
        (folder / "current_tracer").write_text("timerlat")
        pipe = os.open(folder / "trace_pipe", os.O_RDONLY | os.O_NONBLOCK)
        rest, end = "", time.monotonic() + seconds
        try:
            while time.monotonic() < end:
                try:
                    text = rest + os.read(pipe, 1 << 16).decode(errors="replace")
                except BlockingIOError:
                    time.sleep(0.02)
                    continue
                whole, _, rest = text.rpartition("\n")
                for kind, value in SAMPLE.findall(whole):
                    samples[kind].append(int(value))
        finally:
            os.close(pipe)
    finally:
        (folder / "current_tracer").write_text("nop")
        folder.rmdir()
    realtime = Path("/sys/kernel/realtime")
    return {
        "kernel": platform.release(),
        "preempt_rt": realtime.exists() and realtime.read_text().strip() == "1",
        "seconds": seconds,
        "microseconds": summarise(samples, budget_us),
    }
