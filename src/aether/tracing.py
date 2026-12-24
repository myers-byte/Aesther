"""OpenTelemetry traces, sent as OTLP over HTTP to a collector you name. Off until you do."""

import contextlib
import json
import queue
import re
import secrets
import threading
import time
from contextvars import ContextVar
from urllib.request import Request, urlopen

_current = ContextVar("span", default=None)


def parent_of(header):
    """Read a W3C ``traceparent`` header."""
    found = re.fullmatch(r"00-([0-9a-f]{32})-([0-9a-f]{16})-[0-9a-f]{2}", header or "")
    return (found[1], found[2]) if found and set(found[1]) != {"0"} else None


def _value(value):
    if isinstance(value, bool):
        return {"boolValue": value}
    return {"intValue": str(value)} if isinstance(value, int) else {"stringValue": str(value)[:1024]}


class Tracer:
    def __init__(self, endpoint=lambda: "", version=""):
        self.endpoint, self.version = endpoint, version
        self.waiting, self.sent, self.lost = queue.Queue(maxsize=2000), 0, 0
        self.recent = []
        self._thread, self._stop = None, threading.Event()

    @contextlib.contextmanager
    def span(self, name, parent=None, **details):
        above = _current.get() or parent
        trace, span = above[0] if above else secrets.token_hex(16), secrets.token_hex(8)
        mark, begin, failed = _current.set((trace, span)), time.time_ns(), None
        try:
            yield details
        except BaseException as error:
            failed = f"{type(error).__name__}: {error}"
            raise
        finally:
            _current.reset(mark)
            attributes = [{"key": key, "value": _value(value)} for key, value in details.items()]
            item = {
                "traceId": trace,
                "spanId": span,
                "name": name,
                "kind": 1 if above and above is not parent else 2,
                "startTimeUnixNano": str(begin),
                "endTimeUnixNano": str(time.time_ns()),
                "attributes": attributes,
                "status": {"code": 2, "message": failed[:300]} if failed else {"code": 1},
            }
            if above:
                item["parentSpanId"] = above[1]
            self.recent = [*self.recent[-199:], item]
            if self.endpoint():
                try:
                    self.waiting.put_nowait(item)
                except queue.Full:
                    self.lost += 1

    def flush(self):
        spans = []
        with contextlib.suppress(queue.Empty):
            while len(spans) < 500:
                spans.append(self.waiting.get_nowait())
        if not spans:
            return 0
        names = {"service.name": "aether", "service.version": self.version}
        resource = {"attributes": [{"key": key, "value": _value(value)} for key, value in names.items()]}
        body = {
            "resourceSpans": [{"resource": resource, "scopeSpans": [{"scope": {"name": "aether"}, "spans": spans}]}]
        }
        url = self.endpoint().rstrip("/") + "/v1/traces"
        try:
            urlopen(Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"}), timeout=10).close()
            self.sent += len(spans)
        except (OSError, ValueError):
            self.lost += len(spans)
        return len(spans)

    def overview(self):
        shown = [
            {
                "trace": item["traceId"],
                "name": item["name"],
                "at": int(item["startTimeUnixNano"]) / 1e9,
                "ms": round((int(item["endTimeUnixNano"]) - int(item["startTimeUnixNano"])) / 1e6, 2),
                "ok": item["status"]["code"] == 1,
                "details": {a["key"]: next(iter(a["value"].values())) for a in item["attributes"]},
            }
            for item in reversed(self.recent)
        ]
        return {"endpoint": self.endpoint(), "sent": self.sent, "lost": self.lost, "recent": shown}

    def start(self):
        def loop():
            while not self._stop.wait(5):
                while self.endpoint() and self.flush() == 500:
                    pass

        self._thread = threading.Thread(target=loop, daemon=True, name="tracing")
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self.endpoint():
            self.flush()
