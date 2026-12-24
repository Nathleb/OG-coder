"""A guard on the server's memory: the server shares the RAM of WSL with everything else, and
once a computation that grew without end took it all, so the system killed the server and
other programs with it. Past a soft limit the running computations are stopped and the
caches emptied; past a hard one, a computation that cannot be stopped (inside a library call)
is still growing, and the server leaves before the system has to choose what to kill."""

from __future__ import annotations

import os
import sys
import threading
import time
from collections.abc import Callable

from .cache import MEMORY, CacheMemory, give_back
from .progress import Jobs, TooMuchMemory

SOFT_SHARE = 0.5  # of the machine's memory: past it the running computations stop
HARD_SHARE = 0.75  # past it the server leaves
PERIOD = 0.2  # s between two looks
# once it has acted, the guard acts again only when the memory has grown by this share of the
# soft limit, or after it fell below REARM of it: memory a stopped computation still holds,
# or that the C heap keeps, would otherwise stop every new computation the moment it starts
GROWTH = 0.05
REARM = 0.9
GB = 1024**3


def machine_bytes() -> int:
    return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")


def resident_bytes() -> int:
    """The server's resident memory, 0 where /proc is not there."""
    try:
        with open("/proc/self/statm") as f:
            return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except OSError:
        return 0


def _log(message: str) -> None:
    print(f"OG-coder : {message}", file=sys.stderr, flush=True)


class MemoryGuard:
    def __init__(
        self,
        jobs: Jobs,
        soft: int | None = None,
        hard: int | None = None,
        resident: Callable[[], int] = resident_bytes,
        leave: Callable[[int], object] = os._exit,
        caches: CacheMemory = MEMORY,
    ) -> None:
        total = machine_bytes()
        self.jobs = jobs
        self.soft = soft if soft is not None else int(total * SOFT_SHARE)
        self.hard = hard if hard is not None else int(total * HARD_SHARE)
        self.resident = resident
        self.leave = leave
        self.caches = caches
        self.acted_at: int | None = None  # the memory when the guard last stopped the jobs

    def check(self) -> None:
        """One look at the memory, and what it calls for."""
        used = self.resident()
        if used > self.hard:
            _log(
                f"{used / GB:.1f} Go de mémoire, plus que la limite de {self.hard / GB:.1f} Go : "
                "un calcul qui ne s'arrête pas grossit encore, le serveur s'arrête. "
                "Relancez og-coder."
            )
            self.leave(3)
            return
        if used <= self.soft * REARM:
            self.acted_at = None
        if used <= self.soft:
            return
        if self.acted_at is not None and used <= self.acted_at + self.soft * GROWTH:
            return  # what it stopped has not given its memory back yet: it is not growing
        self.acted_at = used
        reason = TooMuchMemory(
            f"Calcul arrêté : il demandait plus de {self.soft / GB:.0f} Go de mémoire. "
            "Allégez ses réglages (un espacement plus large, une image moins grande) et relancez."
        )
        for job in self.jobs.stop_all(reason):
            _log(f"{used / GB:.1f} Go de mémoire : calcul arrêté à l'étape « {job.stage} ».")
        self.caches.drop_all()
        give_back()

    def run(self) -> None:
        while True:
            self.check()
            time.sleep(PERIOD)

    def start(self) -> None:
        threading.Thread(target=self.run, name="memory-guard", daemon=True).start()
