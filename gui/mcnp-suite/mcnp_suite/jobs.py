"""Background jobs and a small server-side store (local, single-user app).

Conversion and meshing take seconds to minutes, too long for one Dash request, and their
results (OpenCASCADE shapes, tet meshes) are too big for the browser.  A job runs in a
thread; the page polls its log with a ``dcc.Interval`` and picks up the result's key in
``STORE`` when it is done.

    jid = start("mesh", fn, args...)     # fn(job, *args) -> result; job.log(msg) reports
    j = get(jid); j.status, j.lines, j.result, j.error
    cancel(jid)                          # the job's next job.log() raises Cancelled

    jid = start_process("check", "pkg.mod:fn", args...)   # fn(report, *args), in a process
                                         # of its own (``worker``): cancel kills it
"""
from __future__ import annotations

import os
import pickle
import subprocess
import sys
import tempfile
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


def start_process(kind: str, target: str, *args) -> str:
    """Run ``target`` ("module:function", called as ``function(report, *args)``) in a
    process of its own (``mcnp_suite.worker``): heavy work there doesn't slow the app.
    Same job interface as ``start``; the result comes back pickled; cancel kills the
    process."""
    job = Job(kind)
    fd, out = tempfile.mkstemp(prefix="mcnp-suite-", suffix=".pkl")
    os.close(fd)
    errf = tempfile.TemporaryFile()
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(p for p in sys.path if p))
    proc = subprocess.Popen([sys.executable, "-m", "mcnp_suite.worker"],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errf,
                            env=env)
    proc.stdin.write(pickle.dumps({"target": target, "args": list(args), "out": out}))
    proc.stdin.close()

    def watch():
        job._cancel.wait()
        if proc.poll() is None:
            proc.kill()

    def run():
        try:
            for raw in proc.stdout:
                msg = raw.decode("utf-8", "replace").strip()
                if msg:
                    job.lines.append(msg)
                    del job.lines[:-200]
            rc = proc.wait()
            if job._cancel.is_set():
                job.status = "cancelled"
            elif rc == 0:
                with open(out, "rb") as fh:
                    job.result = pickle.load(fh)
                job.status = "done"
            else:
                errf.seek(0)
                tail = errf.read().decode("utf-8", "replace").strip().splitlines()
                last = next((ln for ln in reversed(tail) if ln.strip()), f"exit code {rc}")
                if rc != 2:                               # a crash: its traceback
                    sys.stderr.write("\n".join(tail[-30:]) + "\n")
                job.error = last
                job.status = "error"
        except Exception as e:                        # noqa: BLE001 - shown in the panel
            job.error = f"{type(e).__name__}: {e}"
            job.status = "error"
        finally:
            job.finished = time.time()
            errf.close()
            try:
                os.unlink(out)
            except OSError:
                pass
            job._cancel.set()                         # (lets the watcher go)

    with _LOCK:
        _JOBS[job.id] = job
        while len(_JOBS) > 50:
            _JOBS.popitem(last=False)
    threading.Thread(target=watch, name=f"watch-{kind}", daemon=True).start()
    threading.Thread(target=run, name=f"proc-{kind}", daemon=True).start()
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
