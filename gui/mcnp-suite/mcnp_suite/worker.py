"""A job in a process of its own (``jobs.start_process``): ``python -m mcnp_suite.worker``
reads ``{"target": "module:function", "args": [...], "out": path}`` (a pickle) from
stdin, runs ``function(report, *args)``, prints each ``report(msg)`` as a line on stdout
and writes the result (a pickle) to ``out``. Exit code 2: a ValueError or
FileNotFoundError (its message on stderr, no traceback). Long numerical work there doesn't
hold the app's interpreter (the GIL), so the interface stays responsive meanwhile."""
from __future__ import annotations

import importlib
import pickle
import sys


def main() -> int:
    req = pickle.load(sys.stdin.buffer)
    mod, _, name = req["target"].partition(":")
    fn = getattr(importlib.import_module(mod), name)

    def report(msg) -> None:
        sys.stdout.write(str(msg).replace("\n", " ") + "\n")
        sys.stdout.flush()
    try:
        result = fn(report, *req.get("args", ()))
    except (ValueError, FileNotFoundError) as e:     # a deck it can't use: said, no trace
        sys.stderr.write(f"{type(e).__name__}: {e}\n")
        return 2
    with open(req["out"], "wb") as fh:
        pickle.dump(result, fh, protocol=pickle.HIGHEST_PROTOCOL)
    return 0


if __name__ == "__main__":
    sys.exit(main())
