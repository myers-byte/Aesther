"""Watches for what an operator should act on, and says what to do about it."""

import collections
import json
import shutil
import threading
import time
from urllib.request import Request, urlopen

RUNBOOK = {
    "disk_low": "Delete old checkpoints and images, or give AETHER a larger disk.",
    "guest_crashed": "Open the guest's console for its last words, then rewind it or turn on healing.",
    "guest_unusual": "Open the guest's readings and history. A backup or an update can also look like this.",
    "jobs_failing": "Open Jobs and read the last errors.",
    "worker_silent": "Restart the service. Jobs that were running start again by themselves.",
    "slow_answers": "Look for a busy processor or disk under Overview.",
    "failed_answers": "Open Diagnostics and the service's log.",
    "ledger_problem": "Stop the service, keep a copy of the ledger, and restore the last backup.",
    "files_changed": "Install AETHER again from a release you trust, and find out who changed it.",
}


class Alerts:
    def __init__(self, store, guardian, data_dir, clock=time.time, webhook=lambda: ""):
        self.store, self.guardian, self.data_dir = store, guardian, data_dir
        self.clock, self.webhook = clock, webhook
        self.active, self.past = {}, collections.deque(maxlen=200)
        self.answers = collections.deque(maxlen=5000)
        self.extra = {}  # name -> function returning (subject, text) pairs
        self._lock = threading.Lock()

    def answered(self, status, seconds):
        self.answers.append((self.clock(), status, seconds))

    def objectives(self):
        """The two promises the API makes, over the last hour."""
        recent = [item for item in list(self.answers) if item[0] > self.clock() - 3600]
        if not recent:
            return {"answers": 0}
        good = sum(status < 500 for _, status, _ in recent)
        slow = sorted(seconds for *_, seconds in recent)[int(len(recent) * 0.95) - 1 if len(recent) > 1 else 0]
        return {
            "answers": len(recent),
            "succeeded_percent": round(100 * good / len(recent), 3),
            "goal_percent": 99.9,
            "slowest_5_percent_ms": round(slow * 1000, 1),
            "goal_ms": 500,
        }

    def _found(self):
        now = self.clock()
        usage = shutil.disk_usage(self.data_dir)
        if usage.free < max(2 << 30, usage.total // 20):
            yield "disk_low", "disk", f"{usage.free >> 20} MiB free"
        for vm_id, guard in self.guardian.overview().get("guests", {}).items():
            if guard.get("condition") in ("crashed", "silent"):
                yield "guest_crashed", f"guest:{vm_id}", guard["condition"]
        for entry in self.store.ledger.entries(event="unusual_load", after=now - 900, limit=20):
            yield "guest_unusual", entry["subject"], f"load {entry['details'].get('load')}"
        failed = [
            job for job in self.store.list() if job["status"] == "failed" and now - (job.get("updated_at") or 0) < 900
        ]
        if len(failed) >= 3:
            yield "jobs_failing", "jobs", f"{len(failed)} jobs failed in 15 minutes"
        workers = self.store.list_workers()
        if workers and not any(worker["healthy"] for worker in workers):
            yield "worker_silent", "workers", "no worker has reported"
        goal = self.objectives()
        if goal["answers"] >= 50:
            if goal["succeeded_percent"] < goal["goal_percent"]:
                yield "failed_answers", "api", f"{goal['succeeded_percent']}% of answers succeeded"
            if goal["slowest_5_percent_ms"] > goal["goal_ms"]:
                yield "slow_answers", "api", f"1 in 20 answers took {goal['slowest_5_percent_ms']} ms"
        for name, look in self.extra.items():
            for subject, text in look():
                yield name, subject, text

    def tick(self, running=None):
        with self._lock:
            found = {(name, subject): text for name, subject, text in self._found()}
            news = []
            for key, text in found.items():
                if key not in self.active:
                    news.append(self._event(key, text, "started"))
                    self.active[key] = {"since": self.clock()}
                self.active[key]["text"] = text
            for key in set(self.active) - set(found):
                news.append(self._event(key, self.active.pop(key)["text"], "ended"))
        for item in news:
            self._send(item)

    def _event(self, key, text, what):
        item = {"at": self.clock(), "name": key[0], "subject": key[1], "text": text, "what": what}
        self.past.append(item)
        self.store.audit("alerts", f"alert_{what}", key[1], {"alert": key[0], "text": text})
        return item

    def _send(self, item):
        url = self.webhook()
        if not url:
            return
        body = {"text": f"AETHER: {item['name']} {item['what']}: {item['subject']} {item['text']}", **item}

        def post():
            try:
                urlopen(
                    Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"}), timeout=10
                ).close()
            except (OSError, ValueError) as error:
                print(f"aether-alerts: the message was not delivered: {error}", flush=True)

        threading.Thread(target=post, daemon=True).start()

    def overview(self):
        with self._lock:
            active = [
                {"name": name, "subject": subject, **item, "do": RUNBOOK.get(name, "")}
                for (name, subject), item in self.active.items()
            ]
            return {"active": active, "past": list(self.past)[::-1], "objectives": self.objectives()}
