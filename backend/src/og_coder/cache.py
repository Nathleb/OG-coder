"""The caches of the open documents, bounded in count and, all together, in bytes.

Each cache keeps its last entries, up to a count. Every cache of every document also
shares one memory budget: past it, the entries used least recently go, whichever document
they belong to, so an old document's grey images and cleanups make room for the open one's.
"""

from __future__ import annotations

import ctypes
import itertools
import threading
import weakref
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import fields, is_dataclass
from operator import attrgetter

import numpy as np
from PIL import Image

CACHE_BYTES = 2 * 1024**3  # every document's caches together
ARRAY_OVERHEAD = 112  # bytes, a numpy array object besides its data

_nbytes = attrgetter("nbytes")


def footprint(value: object) -> int:
    """About how many bytes a cached value holds: its arrays, images, bytes and texts. A
    list held twice counts once; an array in two lists (a line kept by several steps of a cleanup)
    counts twice, which errs on the safe side and stays fast on a million lines."""
    return _walk(value, set())


def _walk(value: object, seen: set[int]) -> int:
    if isinstance(value, np.ndarray):
        return value.nbytes + ARRAY_OVERHEAD
    if isinstance(value, bytes | bytearray | str):  # a G-code text, an answer made
        return len(value)
    if isinstance(value, Image.Image):
        return value.width * value.height * len(value.getbands())
    if isinstance(value, list | tuple):
        if id(value) in seen:
            return 0
        seen.add(id(value))
        if value and isinstance(value[0], np.ndarray) and isinstance(value[-1], np.ndarray):
            try:  # a list of lines: summed in C, it may hold a million
                return int(sum(map(_nbytes, value))) + (8 + ARRAY_OVERHEAD) * len(value)
            except AttributeError:
                pass  # not only arrays
        return 8 * len(value) + sum(_walk(v, seen) for v in value)
    if isinstance(value, dict):
        return sum(_walk(k, seen) + _walk(v, seen) for k, v in value.items())
    if is_dataclass(value) and not isinstance(value, type):
        return sum(_walk(getattr(value, f.name), seen) for f in fields(value))
    return 0


class CacheMemory:
    """The bytes the caches hold together, entry by entry, the least recently used first."""

    def __init__(self, limit: int = CACHE_BYTES) -> None:
        self.limit = limit
        self.total = 0
        self._lock = threading.Lock()
        # (cache serial, key) -> (the cache, a token of the stored value, its size)
        self._entries: OrderedDict[tuple[int, str], tuple[weakref.ref[Lru], object, int]] = (
            OrderedDict()
        )
        self._dead: list[int] = []  # caches collected: their entries go at the next add

    def add(self, cache: Lru, key: str, token: object, size: int) -> list[tuple[Lru, str, object]]:
        """Count a new entry; returns the entries that must go to stay within the limit,
        never this one."""
        out: list[tuple[Lru, str, object]] = []
        with self._lock:
            self._forget_dead()
            entry = (cache.serial, key)
            old = self._entries.pop(entry, None)
            if old is not None:
                self.total -= old[2]
            self._entries[entry] = (weakref.ref(cache), token, size)
            self.total += size
            while self.total > self.limit and len(self._entries) > 1:
                (serial, k), (ref, tok, n) = next(iter(self._entries.items()))
                if (serial, k) == entry:
                    break
                del self._entries[(serial, k)]
                self.total -= n
                owner = ref()
                if owner is not None:
                    out.append((owner, k, tok))
        return out

    def touch(self, cache: Lru, key: str) -> None:
        with self._lock:
            entry = (cache.serial, key)
            if entry in self._entries:
                self._entries.move_to_end(entry)

    def remove(self, cache: Lru, keys: list[str]) -> None:
        with self._lock:
            for key in keys:
                old = self._entries.pop((cache.serial, key), None)
                if old is not None:
                    self.total -= old[2]

    def drop_all(self) -> None:
        """Let every entry of every cache go (the memory guard, past its limit)."""
        with self._lock:
            entries = list(self._entries.values())
            keys = list(self._entries)
            self._entries.clear()
            self.total = 0
        for (_, key), (ref, token, _) in zip(keys, entries, strict=True):
            owner = ref()
            if owner is not None:
                owner._drop(key, token)

    def collected(self, serial: int) -> None:
        """A cache was garbage collected (a document closed without release): may run inside
        any other call, so it only leaves a note."""
        self._dead.append(serial)

    def _forget_dead(self) -> None:
        if not self._dead:
            return
        dead = set(self._dead)
        self._dead.clear()
        for entry in [e for e in self._entries if e[0] in dead]:
            self.total -= self._entries.pop(entry)[2]


MEMORY = CacheMemory()

try:
    _LIBC: ctypes.CDLL | None = ctypes.CDLL("libc.so.6")
except OSError:  # not glibc
    _LIBC = None


def give_back() -> None:
    """Hand the C heap's free memory back to the system: glibc keeps it otherwise, so the
    buffers of an image's decoding, or a freed document, would stay in the server's RSS."""
    if _LIBC is not None:
        _LIBC.malloc_trim(0)


_serials = itertools.count()


class Lru(OrderedDict[str, object]):
    """A small cache shared by the requests of one document, which run in threads:
    the main computation and the variants (APE-8) of the same document at once. It keeps
    its last `size` entries, and the shared memory budget may take its oldest."""

    def __init__(self, size: int, memory: CacheMemory = MEMORY) -> None:
        super().__init__()
        self._lock = threading.Lock()
        self._size = size
        self._memory = memory
        self._tokens: dict[str, object] = {}
        self.serial = next(_serials)
        weakref.finalize(self, memory.collected, self.serial)

    def put(self, key: str, value: object) -> None:
        size = footprint(value)  # outside the lock: a cleanup holds a million lines
        token = object()
        with self._lock:
            self[key] = value
            self.move_to_end(key)
            self._tokens[key] = token
            dropped = []
            while len(self) > self._size:
                old, _ = self.popitem(last=False)
                self._tokens.pop(old, None)
                dropped.append(old)
        self._memory.remove(self, dropped)
        for cache, k, tok in self._memory.add(self, key, token, size):
            cache._drop(k, tok)

    def _drop(self, key: str, token: object) -> None:
        """The budget let this entry go; unless it was stored again since."""
        with self._lock:
            if self._tokens.get(key) is token:
                del self[key]
                del self._tokens[key]

    def peek(self, key: str) -> object | None:
        with self._lock:
            value = self.get(key)
            if value is not None:
                self.move_to_end(key)
        if value is not None:
            self._memory.touch(self, key)
        return value

    def fetch(self, key: str, make: Callable[[], object]) -> object:
        """The cached value, or `make()` stored; computed outside the lock."""
        value = self.peek(key)
        if value is None:
            value = make()
            self.put(key, value)
        return value

    def release(self) -> None:
        """Empty the cache and give its bytes back to the budget."""
        with self._lock:
            keys = list(self)
            self.clear()
            self._tokens.clear()
        self._memory.remove(self, keys)
