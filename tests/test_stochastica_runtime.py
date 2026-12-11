import time

from aether.stochastica_runtime import StochasticaRuntime


def test_supervisor_starts_and_reports_live_keep_alive():
    runtime = StochasticaRuntime(period_seconds=0.02)
    try:
        runtime.start()
        time.sleep(0.12)
        state = runtime.snapshot()
        assert state["state"] == "LIVE"
        assert state["keep_alive"] is True
        assert runtime.keep_alive() is True
        assert state["ticks"] >= 2
        assert state["temporal_model"]["updates"] >= 1
        assert state["uptime_seconds"] >= 0
        assert state["physical_entropy_credit_bits"] == 0
        assert state["clock_source"] == "host time.monotonic_ns + time.time_ns"
    finally:
        assert runtime.stop()


def test_supervisor_start_is_idempotent_and_stop_is_terminal():
    runtime = StochasticaRuntime(period_seconds=0.02)
    first = runtime.start()
    thread = runtime._thread
    second = runtime.start()
    assert runtime._thread is thread
    assert first["service"] == second["service"] == "stochastica-runtime"
    assert runtime.stop()
    assert runtime.snapshot()["keep_alive"] is False
