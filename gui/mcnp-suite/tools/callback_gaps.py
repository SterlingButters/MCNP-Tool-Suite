"""Which of the app's server callbacks the browser tests never set off.

    MCNP_SUITE_CALLBACK_LOG=/tmp/cb.log python -m pytest tests/gui
    python tools/callback_gaps.py /tmp/cb.log

With ``MCNP_SUITE_CALLBACK_LOG`` set, the browser tests' server (tests/gui/conftest.py)
installs ``install`` before the app: every callback request is appended to the file as
``[output, changed props]``. This script then lists every server callback the app
registers that no request reached, with the function that would have run (clientside
callbacks run in the browser and aren't counted).
"""
from __future__ import annotations

import io
import json
import os
import sys
import threading
from pathlib import Path


def install(path: str) -> None:
    """Log every Dash callback request the server answers to ``path`` (one JSON line
    each). Wraps Flask's WSGI entry, so it must run before the app's server is made."""
    import flask
    orig = flask.Flask.wsgi_app
    lock = threading.Lock()

    def logged(self, environ, start_response):
        try:
            if environ.get("PATH_INFO", "").endswith("_dash-update-component"):
                n = int(environ.get("CONTENT_LENGTH") or 0)
                raw = environ["wsgi.input"].read(n)
                environ["wsgi.input"] = io.BytesIO(raw)
                body = json.loads(raw or b"{}")
                with lock, open(path, "a") as f:
                    f.write(json.dumps([body.get("output", ""),
                                        body.get("changedPropIds", [])]) + "\n")
        except Exception:                                 # noqa: BLE001 - never in the way
            pass
        return orig(self, environ, start_response)

    flask.Flask.wsgi_app = logged


def gaps(log: str) -> tuple[dict, dict]:
    """({output: function} of every server callback, {output: times called})."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import mcnp_suite.app  # noqa: F401  (registers every callback)
    from dash._callback import GLOBAL_CALLBACK_LIST, GLOBAL_CALLBACK_MAP
    seen: dict = {}
    for ln in open(log):
        out = json.loads(ln)[0]
        seen[out] = seen.get(out, 0) + 1
    server = {}
    for cb in GLOBAL_CALLBACK_LIST:
        if cb.get("clientside_function"):
            continue
        fn = GLOBAL_CALLBACK_MAP.get(cb["output"], {}).get("callback")
        fn = getattr(fn, "__wrapped__", fn)
        server[cb["output"]] = (f"{getattr(fn, '__module__', '?').replace('mcnp_suite.', '')}"
                                f".{getattr(fn, '__name__', '?')}")
    return server, seen


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv or not os.path.isfile(argv[0]):
        print(__doc__)
        return 2
    server, seen = gaps(argv[0])
    never = sorted((f, out) for out, f in server.items() if out not in seen)
    print(f"{len(server)} server callbacks; the tests set off {len(server) - len(never)}, "
          f"never {len(never)}:")
    for f, out in never:
        print(f"  {f:50s} {out[:100]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
