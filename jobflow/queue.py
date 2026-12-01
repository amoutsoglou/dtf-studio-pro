"""
queue.py - Ουρά εργασιών (batch). Ένα worker thread, εργασίες με τις δικές τους
ρυθμίσεις. Η λίστα αποθηκεύεται, οπότε ό,τι δεν τελείωσε ξαναεμφανίζεται.
"""
import os
import threading
import time
import traceback
import uuid
from dataclasses import dataclass, field, asdict
from typing import Callable, List, Optional

from jobflow.storage import load_json, save_json
from jobflow import history

FILE = "queue.json"


@dataclass
class Job:
    input: str
    settings: dict
    outdir: str
    copies: int = 1
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    status: str = "pending"      # pending / running / done / error / cancelled
    message: str = ""
    outputs: List[str] = field(default_factory=list)
    progress: float = 0.0

    @property
    def name(self):
        return os.path.basename(self.input) if self.input else self.settings.get("mode", "job")


class JobQueue:
    def __init__(self, on_change: Optional[Callable[[], None]] = None):
        self.jobs: List[Job] = [Job(**d) for d in load_json(FILE, [])]
        for j in self.jobs:
            if j.status == "running":
                j.status = "pending"
        self.on_change = on_change
        self._lock = threading.Lock()
        self._thread = None
        self._stop = False
        self.paused = False

    def _changed(self):
        with self._lock:
            save_json(FILE, [asdict(j) for j in self.jobs if j.status != "done"][:500])
        if self.on_change:
            try:
                self.on_change()
            except Exception:
                pass

    def add(self, job: Job):
        self.jobs.append(job)
        self._changed()

    def remove(self, job_id: str):
        self.jobs = [j for j in self.jobs if j.id != job_id or j.status == "running"]
        self._changed()

    def clear_finished(self):
        self.jobs = [j for j in self.jobs if j.status in ("pending", "running")]
        self._changed()

    def move(self, job_id: str, delta: int):
        i = next((k for k, j in enumerate(self.jobs) if j.id == job_id), None)
        if i is None:
            return
        k = max(0, min(len(self.jobs) - 1, i + delta))
        self.jobs.insert(k, self.jobs.pop(i))
        self._changed()

    def retry(self, job_id: str):
        for j in self.jobs:
            if j.id == job_id and j.status in ("error", "cancelled"):
                j.status, j.message, j.progress = "pending", "", 0.0
        self._changed()

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def start(self):
        self.paused = False
        if self.running:
            return
        self._stop = False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop = True

    def _run(self):
        from core.settings import JobSettings
        from core.pipeline import build_print, export_result
        from jobflow.cost import estimate
        while not self._stop:
            if self.paused:
                time.sleep(0.3)
                continue
            job = next((j for j in self.jobs if j.status == "pending"), None)
            if job is None:
                break
            job.status, job.progress = "running", 0.0
            self._changed()
            try:
                s = JobSettings.from_dict(job.settings)

                def prog(msg, f, j=job):
                    j.message, j.progress = msg, f
                    if self.on_change:
                        self.on_change()
                res = build_print(job.input if job.input else None, s, progress=prog)
                os.makedirs(job.outdir, exist_ok=True)
                stem = os.path.splitext(os.path.basename(job.input))[0] if job.input else s.mode
                out = os.path.join(job.outdir, f"{stem}_{s.mode}.pdf")
                job.outputs = export_result(res, out)
                c = estimate(res, copies=job.copies)
                job.status, job.progress = "done", 1.0
                job.message = f"OK · {c.price:.2f} €"
                history.add({"mode": s.mode, "input": job.input, "output": out,
                             "size_mm": f"{res.width_mm:.0f}x{res.height_mm:.0f}",
                             "passes": len([x for x in res.separations if x.kind != 'cut']),
                             "cost": c.total_cost, "price": c.price, "status": "ok"})
            except Exception as ex:
                job.status, job.message = "error", str(ex)
                traceback.print_exc()
            self._changed()
        self._thread = None
        self._changed()
