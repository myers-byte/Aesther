"""Process supervision: systemd notification, watchdog and startup reconciliation."""

import os
import socket
import threading

from .diagnostics import health_snapshot


def systemd_notify(message):
    address = os.environ.get("NOTIFY_SOCKET")
    if not address:
        return False
    if address.startswith("@"):
        address = "\0" + address[1:]
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as client:
            client.connect(address)
            client.sendall(message.encode("utf-8"))
        return True
    except OSError as error:
        print("aether-systemd-notify:", error, flush=True)
        return False


def start_keepalive_watchdog(store, runtime, runner):
    try:
        watchdog_usec = int(os.environ.get("WATCHDOG_USEC", "0"))
    except ValueError:
        watchdog_usec = 0
    systemd_mode = watchdog_usec > 0 and bool(os.environ.get("NOTIFY_SOCKET"))
    container_mode = not systemd_mode and os.environ.get("AETHER_WATCHDOG_EXIT_ON_FAILURE") == "1"
    if not systemd_mode and not container_mode:
        return None, None
    if systemd_mode:
        interval = max(1.0, min(watchdog_usec / 3_000_000.0, 10.0))
        failure_limit = 1
    else:
        try:
            interval = max(0.1, float(os.environ.get("AETHER_WATCHDOG_INTERVAL_S", "5")))
            failure_limit = max(1, int(os.environ.get("AETHER_WATCHDOG_FAILURE_LIMIT", "6")))
        except ValueError:
            interval, failure_limit = 5.0, 6
    stop_event = threading.Event()

    def heartbeat():
        failures = 0
        while not stop_event.wait(interval):
            health = health_snapshot(store, runtime, runner)
            if health["ok"]:
                failures = 0
                if systemd_mode:
                    systemd_notify("WATCHDOG=1")
                continue
            failures += 1
            print(
                "aether-watchdog: critical health failure {}/{}: {}".format(failures, failure_limit, health["checks"]),
                flush=True,
            )
            if container_mode and failures >= failure_limit:
                print("aether-watchdog: terminating unhealthy process for restart-policy recovery", flush=True)
                os._exit(1)
                return
            # In systemd mode, withholding WATCHDOG=1 lets systemd restart the
            # service after WatchdogSec. Container mode exits after a bounded
            # consecutive-failure window so restart: unless-stopped can recover.

    thread = threading.Thread(target=heartbeat, name="aether-keepalive-watchdog", daemon=True)
    thread.start()
    return stop_event, thread


def reconcile_vms_at_startup(vmfleet):
    """Best-effort, fail-closed reconciliation before accepting API traffic."""
    try:
        report = vmfleet.reconcile()
        summary = report.get("summary", {})
        print(
            "AETHER VM startup reconciliation: "
            f"verified={summary.get('verified', 0)} fail_closed={summary.get('fail_closed', 0)} "
            f"unavailable={summary.get('unavailable', 0)}; autostart=disabled",
            flush=True,
        )
        return report
    except Exception as error:
        # Keep the control plane available for operator diagnosis. VM starts
        # still pass through fail-closed fleet state inspection.
        print(f"WARNING: AETHER VM startup reconciliation failed: {error}", flush=True)
        return {"error": str(error), "autostart": False, "signals_sent": False}
