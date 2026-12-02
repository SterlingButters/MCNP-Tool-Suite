"""Background jobs and a small server-side store (local, single-user app).

Conversion and meshing take seconds to minutes, too long for one Dash request, and their
results (OpenCASCADE shapes, tet meshes) are too big for the browser.  A job runs in a
thread; the page polls its log with a ``dcc.Interval`` and picks up the result's key in
``STORE`` when it is done.

    jid = start("mesh", fn, args...)     # fn(job, *args) -> result; job.log(msg) reports
    j = get(jid); j.status, j.lines, j.result, j.error
    cancel(jid)                          # the job's next job.log() raises Cancelled
"""
from __future__ import annotations

import threading
import time
import traceback
import uuid
from collections import OrderedDict
from typing import Any, Callable, List, Optional


class Cancelled(Exception):
    pass


class Job:
    def __init__(self, kind: str):
        self.id = uuid.uuid4().hex
        self.kind = kind
        self.status = "running"          # running | done | error | cancelled
        self.lines: List[str] = []
        self.result: Any = None
        self.error: Optional[str] = None
        self.started = time.time()
        self.finished: Optional[float] = None
        self._cancel = threading.Event()

    def log(self, msg: str) -> None:
        if self._cancel.is_set():
            raise Cancelled()
        msg = str(msg).strip()
        if msg:
            self.lines.append(msg)
            del self.lines[:-200]

    @property
    def elapsed(self) -> float:
        return (self.finished or time.time()) - self.started


_JOBS: "OrderedDict[str, Job]" = OrderedDict()
_LOCK = threading.Lock()


def start(kind: str, fn: Callable, *args, **kw) -> str:
    """Run ``fn(job, *args, **kw)`` in a thread; returns the job's id (``get``). The job's
    status, log and result are for a poll callback to read."""
    job = Job(kind)

    def run():
        try:
            job.result = fn(job, *args, **kw)
            job.status = "done"
        except Cancelled:
            job.status = "cancelled"
        except Exception as e:                       # noqa: BLE001 - shown in the panel
            if not isinstance(e, (ValueError, FileNotFoundError)):
                traceback.print_exc()                # a crash, not a deck the job can't use
            job.error = f"{type(e).__name__}: {e}"
            job.status = "error"
        finally:
            job.finished = time.time()

    with _LOCK:
        _JOBS[job.id] = job
        while len(_JOBS) > 50:
            _JOBS.popitem(last=False)
    threading.Thread(target=run, name=f"job-{kind}", daemon=True).start()
    return job.id


def get(jid: Optional[str]) -> Optional[Job]:
    """The job of an id (None: no id, or the server restarted)."""
    return _JOBS.get(jid) if jid else None


def cancel(jid: Optional[str]) -> None:
    """Ask a job to stop (it checks between steps)."""
    j = get(jid)
    if j is not None:
        j._cancel.set()


class Store:
    """Keeps the last ``size`` objects by key (OpenCASCADE models, meshes, views)."""

    def __init__(self, size: int = 12):
        self.size = size
        self._d: "OrderedDict[str, Any]" = OrderedDict()
        self._lock = threading.Lock()

    def put(self, obj: Any, key: Optional[str] = None) -> str:
        key = key or uuid.uuid4().hex
        with self._lock:
            self._d[key] = obj
            self._d.move_to_end(key)
            while len(self._d) > self.size:
                self._d.popitem(last=False)
        return key

    def forget(self, prefixes) -> int:
        """Drop the objects whose keys start with any of ``prefixes``; how many."""
        with self._lock:
            gone = [k for k in self._d if k.startswith(tuple(prefixes))]
            for k in gone:
                del self._d[k]
        return len(gone)

    def get(self, key: Optional[str]) -> Any:
        if not key:
            return None
        with self._lock:
            obj = self._d.get(key)
            if obj is not None:
                self._d.move_to_end(key)
            return obj


STORE = Store()
