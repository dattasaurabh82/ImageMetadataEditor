"""Limits for running in public: a queue for heavy work, limits per visitor address, a daily cap on place lookups."""

import ipaddress
import math
import os
import threading
import time
from collections import OrderedDict, deque
from contextlib import contextmanager
from datetime import date, datetime, timezone


def env_int(name: str, default: int) -> int:
    """A whole number from the environment, or the default."""
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def env_on(name: str, default: bool) -> bool:
    """A switch from the environment: on, off, 1, 0, true, false, yes, no."""
    value = os.environ.get(name, "").strip().lower()
    if value in ("on", "1", "true", "yes"):
        return True
    if value in ("off", "0", "false", "no"):
        return False
    return default


# Settings, all optional environment variables.
MAX_JOBS = max(1, env_int("IME_MAX_JOBS", 2))
MAX_WAITING = max(0, env_int("IME_MAX_WAITING", 10))
MAX_WAIT_SECONDS = 60
RATE_LIMITS = env_on("IME_RATE_LIMITS", True)
BEHIND_PROXY = env_on("IME_BEHIND_PROXY", False)
MAX_PIXELS = max(1, env_int("IME_MAX_MEGAPIXELS", 120)) * 1_000_000
MAX_STORE_BYTES = max(1, env_int("IME_MAX_STORE_MB", 2000)) * 1024 * 1024
MAX_LOOKUPS_PER_DAY = max(0, env_int("IME_MAX_LOOKUPS_PER_DAY", 5000))

# Kind of action to (requests allowed, seconds of the window), per visitor address.
RATES = {
    "upload": (12, 600),
    "apply": (40, 600),
    "preview": (40, 600),
    "suggest": (60, 60),
    "geocode": (15, 60),
    "reverse": (40, 60),
}
MAX_ADDRESSES = 10000


class Busy(Exception):
    """Too many heavy requests are waiting, or this one waited too long."""


class JobQueue:
    """Lets a few heavy jobs run at the same time and keeps a short line for the rest."""

    def __init__(self, max_jobs: int, max_waiting: int, max_wait_seconds: float = MAX_WAIT_SECONDS):
        self._slots = threading.Semaphore(max_jobs)
        self._lock = threading.Lock()
        self.max_waiting = max_waiting
        self.max_wait_seconds = max_wait_seconds
        self.waiting = 0

    def full(self) -> bool:
        """True when the line is full, so a new heavy request would be turned away."""
        return self.max_waiting > 0 and self.waiting >= self.max_waiting

    @contextmanager
    def slot(self):
        """Hold one job slot for the length of the block. Raises Busy instead of waiting too long."""
        if not self._slots.acquire(blocking=False):
            with self._lock:
                if self.waiting >= self.max_waiting:
                    raise Busy
                self.waiting += 1
            try:
                got = self._slots.acquire(timeout=self.max_wait_seconds)
            finally:
                with self._lock:
                    self.waiting -= 1
            if not got:
                raise Busy
        try:
            yield
        finally:
            self._slots.release()


class RateLimiter:
    """Sliding-window limits in memory, per visitor address and kind of action."""

    def __init__(self, rates: dict[str, tuple[int, float]], max_addresses: int = MAX_ADDRESSES):
        self.rates = rates
        self.max_addresses = max_addresses
        self.clock = time.monotonic
        self._hits: OrderedDict[str, dict[str, deque[float]]] = OrderedDict()
        self._lock = threading.Lock()

    def check(self, address: str, kind: str) -> int:
        """Count one request. Returns 0 when it may pass, else the seconds until the next one would."""
        limit, window = self.rates[kind]
        now = self.clock()
        with self._lock:
            kinds = self._hits.setdefault(address, {})
            self._hits.move_to_end(address)
            while len(self._hits) > self.max_addresses:
                self._hits.popitem(last=False)
            times = kinds.setdefault(kind, deque())
            while times and times[0] <= now - window:
                times.popleft()
            if len(times) >= limit:
                return max(1, math.ceil(times[0] + window - now))
            times.append(now)
            return 0

    def sweep(self) -> None:
        """Forget addresses with no request inside any window."""
        now = self.clock()
        with self._lock:
            for address in list(self._hits):
                kinds = self._hits[address]
                if all(not times or times[-1] <= now - self.rates[kind][1] for kind, times in kinds.items()):
                    del self._hits[address]

    def __len__(self) -> int:
        return len(self._hits)


class DailyCap:
    """Counts outside place lookups per UTC day."""

    def __init__(self, limit: int):
        self.limit = limit
        self.today = lambda: datetime.now(timezone.utc).date()
        self._day: date | None = None
        self._count = 0
        self._lock = threading.Lock()

    def take(self) -> bool:
        """Count one lookup. False when today's lookups are used up."""
        today = self.today()
        with self._lock:
            if today != self._day:
                self._day, self._count = today, 0
            if self._count >= self.limit:
                return False
            self._count += 1
            return True


def client_address(peer: str, forwarded: str, behind_proxy: bool) -> str:
    """The visitor's address.

    The X-Forwarded-For text counts only when we run behind a proxy and the direct peer is
    that proxy on this machine. Then the last entry is the one our proxy wrote. In every
    other case the header is ignored, so nobody can fake an address.
    """
    if behind_proxy and forwarded:
        try:
            if ipaddress.ip_address(peer).is_loopback:
                return str(ipaddress.ip_address(forwarded.split(",")[-1].strip()))
        except ValueError:
            pass
    return peer


jobs = JobQueue(MAX_JOBS, MAX_WAITING)
limiter = RateLimiter(RATES)
lookups = DailyCap(MAX_LOOKUPS_PER_DAY)


def allow(address: str, kind: str) -> int:
    """0 when this address may do this kind of action now, else the seconds to wait."""
    return limiter.check(address, kind) if RATE_LIMITS else 0


def reset() -> None:
    """Start again with an empty queue, no counted requests and a fresh daily count."""
    global jobs, limiter, lookups
    jobs = JobQueue(MAX_JOBS, MAX_WAITING)
    limiter = RateLimiter(RATES)
    lookups = DailyCap(MAX_LOOKUPS_PER_DAY)
