"""Progress and cancellation of long computations (ARC-3, GEN-5).

The pipeline calls `tick` between steps (and inside the long loops). A tick
records where the computation is and raises `Cancelled` once the job was
cancelled, by the user or by a newer computation of the same document. A step
running inside a library (skeleton, contours) cannot stop before it returns.

The user's own code (a sketch) has no ticks and may loop forever: it runs inside
`interruptible()`, where cancelling the job raises an exception in its thread at
the next Python instruction.
"""

from __future__ import annotations

import ctypes
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

from pydantic import BaseModel

Tick = Callable[[str, float | None], None]


def no_tick(stage: str, fraction: float | None = None) -> None:
    """Default when nobody follows the computation."""


class Cancelled(Exception):
    pass


class Stopped(BaseException):
    """Raised inside running user code by a cancel; a BaseException, so that a sketch's own
    `except Exception` does not swallow it. `interruptible` turns it into `Cancelled`."""


class TimedOut(BaseException):
    """Raised inside running user code past its time limit; `time_limit` turns it into
    `TimeoutError`."""


STOPPED = (Cancelled, Stopped)  # what a computation that was cancelled can raise

_current = threading.local()  # the job of the computation running in this thread


class _Interrupter:
    """Raises an exception in one thread while armed, from any other thread."""

    def __init__(self, exc: type[BaseException]) -> None:
        self.exc = exc
        self._lock = threading.Lock()
        self._thread: int | None = None

    @contextmanager
    def armed(self) -> Iterator[None]:
        me = threading.get_ident()
        with self._lock:
            if self._thread == me:  # already armed by an outer block: it disarms
                nested = True
            else:
                nested, self._thread = False, me
        if nested:
            yield
            return
        try:
            yield
        finally:
            with self._lock:
                self._thread = None

    def fire(self) -> None:
        with self._lock:
            if self._thread is not None:
                ctypes.pythonapi.PyThreadState_SetAsyncExc(
                    ctypes.c_ulong(self._thread), ctypes.py_object(self.exc)
                )
                self._thread = None  # once is enough


class Progress(BaseModel):
    stage: str
    fraction: float | None  # 0 to 1 within the stage, when known
    elapsed: float  # seconds since the start


class Job:
    def __init__(self, tag: str = "") -> None:
        self.tag = tag  # who started it, so that only they cancel it (a variants grid)
        self.started = time.monotonic()
        self.stage = "Démarrage"
        self.fraction: float | None = None
        self.cancelled = threading.Event()
        self.interrupter = _Interrupter(Stopped)  # stops user code running for this job

    def cancel(self) -> None:
        self.cancelled.set()
        self.interrupter.fire()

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

    def start(self, doc_id: str, tag: str = "") -> Job:
        job = Job(tag)
        with self._lock:
            old = self._jobs.get(doc_id)
            if old:
                old.cancel()
            self._jobs[doc_id] = job
        _current.job = job
        return job

    def finish(self, doc_id: str, job: Job) -> None:
        with self._lock:
            if self._jobs.get(doc_id) is job:
                del self._jobs[doc_id]
        if getattr(_current, "job", None) is job:
            _current.job = None

    def get(self, doc_id: str) -> Job | None:
        return self._jobs.get(doc_id)

    def cancel(self, doc_id: str, tag: str | None = None) -> bool:
        """Cancel the running job; with a tag, only if that job carries it."""
        job = self._jobs.get(doc_id)
        if job and (tag is None or job.tag == tag):
            job.cancel()
            return True
        return False


@contextmanager
def interruptible() -> Iterator[None]:
    """Run user code so that cancelling the job of this thread stops it, even in a loop."""
    job: Job | None = getattr(_current, "job", None)
    if job is None:
        yield
        return
    try:
        with job.interrupter.armed():
            if job.cancelled.is_set():  # after arming: a cancel cannot slip in between
                raise Cancelled
            yield
    except Stopped:
        raise Cancelled from None


@contextmanager
def time_limit(seconds: float) -> Iterator[None]:
    """Run user code for `seconds` at most; past that, `TimeoutError`."""
    stop = _Interrupter(TimedOut)
    timer = threading.Timer(seconds, stop.fire)
    timer.daemon = True
    try:
        with stop.armed():
            timer.start()
            yield
    except TimedOut:
        raise TimeoutError from None
    finally:
        timer.cancel()


_WORKERS = ThreadPoolExecutor(2, thread_name_prefix="library")
WAIT_TICK = 0.05  # s, between two ticks while a library call runs in a worker


def in_worker[T](call: Callable[[], T], tick: Tick, stage: str, fraction: float | None) -> T:
    """Run a long library call that lets go of the interpreter (scipy's distance transform,
    its filters) in a worker, ticking meanwhile: a cancel returns at once, and the call's
    result, when it comes, is dropped."""
    future = _WORKERS.submit(call)
    while True:
        try:
            return future.result(timeout=WAIT_TICK)
        except TimeoutError:
            tick(stage, fraction)
