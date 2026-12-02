"""The suite's own settings that outlive a page (the MCNP executable, DATAPATH), kept in
``<user library>/settings.json`` next to the user's library items."""
from __future__ import annotations

import json
import threading
from typing import Any

from .library import user_dir

_LOCK = threading.Lock()


def _path():
    return user_dir() / "settings.json"


def get(key: str, default: Any = None) -> Any:
    """A setting kept between launches (``default`` when unset)."""
    try:
        return json.loads(_path().read_text()).get(key, default)
    except (OSError, ValueError):
        return default


def put(key: str, value: Any) -> None:
    """Keep a setting for later launches."""
    with _LOCK:
        p = _path()
        try:
            data = json.loads(p.read_text())
        except (OSError, ValueError):
            data = {}
        if value in (None, ""):
            data.pop(key, None)
        else:
            data[key] = value
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1, sort_keys=True))
        tmp.replace(p)
