"""Background executor for strictly allowlisted read-only jobs."""
import threading
from .host import snapshot
from .vm import VMManager
class JobWorker:
    def __init__(self,store,interval=.5):
        self.store,self.interval=store,interval; self._stop=threading.Event()
        self._thread=threading.Thread(target=self._run,name="aether-job-worker",daemon=True)
    def start(self): self._thread.start()
    def stop(self): self._stop.set(); self._thread.join(timeout=2)
    def _run(self):
        while not self._stop.is_set():
            job=self.store.claim()
            if not job: self._stop.wait(self.interval); continue
            try:
                if job["kind"]=="host_snapshot": result=snapshot()
                elif job["kind"]=="vm_preflight": result=VMManager().preflight()
                elif job["kind"]=="capacity_estimate":
                    h=snapshot(); result={"cpu_threads":h.get("cpu_count"),"memory_bytes":h.get("memory_bytes",{})}
                else: raise ValueError("Unknown job kind")
                self.store.finish(job["id"],result=result)
            except Exception as exc: self.store.finish(job["id"],error="{0}: {1}".format(type(exc).__name__,exc))
