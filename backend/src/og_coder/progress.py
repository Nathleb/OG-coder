"""Progress and cancellation of long computations (ARC-3, GEN-5).

The pipeline calls `tick` between steps (and inside the long loops). A tick
records where the computation is and raises `Cancelled` once the job was
cancelled, by the user or by a newer computation of the same document. A step
running inside a library (skeleton, contours) cannot stop before it returns.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

from pydantic import BaseModel

Tick = Callable[[str, float | None], None]


def no_tick(stage: str, fraction: float | None = None) -> None:
    """Default when nobody follows the computation."""


class Cancelled(Exception):
    pass


class Progress(BaseModel):
    stage: str
    fraction: float | None  # 0 to 1 within the stage, when known
    elapsed: float  # seconds since the start


class Job:
    def __init__(self) -> None:
        self.started = time.monotonic()
        self.stage = "Démarrage"
        self.fraction: float | None = None
        self.cancelled = threading.Event()

    def tick(self, stage: str, fraction: float | None = None) -> None:
        if self.cancelled.is_set():
            raise Cancelled
        self.stage, self.fraction = stage, fraction

    def progress(self) -> Progress:
        return Progress(
            stage=self.stage, fraction=self.fraction, elapsed=time.monotonic() - self.started
        )


class Jobs:
    """One running computation per document; starting one cancels the previous."""

    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    def start(self, doc_id: str) -> Job:
        job = Job()
        with self._lock:
            old = self._jobs.get(doc_id)
            if old:
                old.cancelled.set()
            self._jobs[doc_id] = job
        return job

    def finish(self, doc_id: str, job: Job) -> None:
        with self._lock:
            if self._jobs.get(doc_id) is job:
                del self._jobs[doc_id]

    def get(self, doc_id: str) -> Job | None:
        return self._jobs.get(doc_id)

    def cancel(self, doc_id: str) -> bool:
        job = self._jobs.get(doc_id)
        if job:
            job.cancelled.set()
        return job is not None
