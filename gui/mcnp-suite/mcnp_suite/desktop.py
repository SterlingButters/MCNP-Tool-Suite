"""The suite as a desktop app, in its own window: ``python -m mcnp_suite``.

Launch, each step started as early as it can be:

1. The server's socket is bound and listening first (127.0.0.1, port 8052 when free:
   a fixed port keeps the page's local storage, such as splitter and column sizes, from
   one launch to the next; any free port otherwise).
2. A thread imports the app (Dash and the panels: the slow part) and serves it on that
   socket.
3. Meanwhile, on the main thread: the splash (inline HTML in the theme's colours, needing
   no server) and the main window, already pointed at the server. Its web engine starts
   up alongside the import, and its first request waits in the socket's queue until the
   server takes it.
4. The main window opens fully transparent (and click-through), not hidden: web engines
   throttle a hidden page's timers and pause its animation frames, which made the first
   draw about 60 % slower in tests. The page reports when it is drawn (the editor is up
   and Dash's first callbacks have settled: ``assets/desktop.js``); the window then turns
   opaque in place and the splash goes, so it never shows half-drawn. (A backend where
   the window can't be made transparent gets a hidden window instead.)

Close: the page tells the launcher when the deck has unsaved changes, and closing then
asks first. Closing stops the server and ends the process; jobs still running (meshing,
a deterministic solve) end with it.

The window's size, place and maximised state are kept in ``desktop.json`` in the library
folder, and the page's storage in ``webview/``. The icon is set per platform: an .ico for
Windows (with the suite's own taskbar group), the Dock icon and the app menu's name on
macOS, a PNG on Linux (GTK / Qt).

Without pywebview, or with no GUI backend for it, the suite opens in the default browser
instead and runs until Ctrl+C. ``python -m mcnp_suite.app`` stays the plain server, for
development (``--debug``) and the tests.
"""
from __future__ import annotations

import json
import logging
import os
import socket
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Dict, List, Optional

APP_NAME = "MCNP Suite"
APP_ID = "MCNPToolSuite.MCNPSuite"          # Windows taskbar grouping
HOST = "127.0.0.1"
PORT = 8052
HERE = Path(__file__).resolve().parent
ICONS = HERE / "icons"
MIN_SIZE = (960, 640)
READY_TIMEOUT = 15              # s after the page loads, if it never reports it's drawn


def user_dir() -> Path:
    """The library folder (as ``library.user_dir``, without importing the library)."""
    return Path(os.environ.get("MCNP_SUITE_LIBRARY", "~/.mcnp-suite")).expanduser()


# ============================================================================ server
def reserve_socket(port: int = PORT, host: str = HOST) -> socket.socket:
    """A listening socket: ``port`` if it is free, else any free port."""
    for p in (port, 0):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if os.name == "nt":                      # never share a port another app holds
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:                                    # but do re-use our own, just closed
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, p))
        except OSError:
            s.close()
            continue
        s.listen(128)
        return s
    raise OSError("no free port for the server")


class Server:
    """The app, imported and served on a reserved socket, in a thread of its own."""

    def __init__(self, sock: socket.socket):
        self.sock = sock
        self.host, self.port = sock.getsockname()[:2]
        self.url = f"http://{self.host}:{self.port}/"
        self.imported = threading.Event()      # the app module is loaded
        self.serving = threading.Event()       # requests are being answered
        self.error: Optional[str] = None
        self.httpd = None
        self._stop = threading.Lock()
        self.t0 = time.perf_counter()
        self.times: Dict[str, float] = {}

    def start(self) -> "Server":
        threading.Thread(target=self._run, name="server", daemon=True).start()
        return self

    def _run(self):
        try:
            from werkzeug.serving import make_server

            from . import app as suite  # the slow part
            self.times["imported"] = time.perf_counter() - self.t0
            self.imported.set()
            logging.getLogger("werkzeug").setLevel(logging.WARNING)
            self.httpd = make_server(self.host, self.port, suite.app.server, threaded=True,
                                     fd=self.sock.fileno())
            self.sock.close()                  # (the server holds its own copy)
            self.times["serving"] = time.perf_counter() - self.t0
            self.serving.set()
            self.httpd.serve_forever(poll_interval=0.2)
        except Exception:                      # noqa: BLE001 - shown on the splash
            self.error = traceback.format_exc()
            traceback.print_exc()
            self.imported.set()
            self.serving.set()

    def stop(self):
        """Stop serving (once, whoever asks first)."""
        with self._stop:
            httpd, self.httpd = self.httpd, None
            if httpd is not None:
                httpd.shutdown()
                httpd.server_close()
            try:
                self.sock.close()
            except OSError:
                pass


# ============================================================================ window
def icon_file(platform: str = sys.platform) -> Path:
    """The window icon for the platform."""
    if platform.startswith("win"):
        return ICONS / "icon.ico"
    if platform == "darwin":
        return ICONS / "icon-macos.png"
    return ICONS / "icon.png"


def load_geometry() -> dict:
    """The window's last size and place ({} the first time)."""
    try:
        return json.loads((user_dir() / "desktop.json").read_text())
    except (OSError, ValueError):
        return {}


def save_geometry(geo: dict) -> None:
    """Keep the window's size and place for the next launch."""
    try:
        user_dir().mkdir(parents=True, exist_ok=True)
        (user_dir() / "desktop.json").write_text(json.dumps(geo))
    except OSError:
        pass


def plan_geometry(saved: dict, screens: List[tuple]) -> dict:
    """Where the window opens: as last closed, when that is still on a screen (at least
    a 200 x 120 corner of it); else centred on the first screen at 85 % of it (capped).
    ``screens``: (x, y, width, height) of each."""
    out = {"width": 1440, "height": 900, "x": None, "y": None,
           "maximized": bool(saved.get("maximized"))}
    if screens:
        sw, sh = screens[0][2], screens[0][3]
        out["width"] = max(MIN_SIZE[0], min(1680, int(0.85 * sw)))
        out["height"] = max(MIN_SIZE[1], min(1050, int(0.85 * sh)))
    try:
        w, h = int(saved["width"]), int(saved["height"])
        x, y = int(saved["x"]), int(saved["y"])
    except (KeyError, TypeError, ValueError):
        return out
    for sx, sy, sw, sh in screens:
        if (min(x + w, sx + sw) - max(x, sx) >= 200
                and min(y + h, sy + sh) - max(y, sy) >= 120):
            out.update(width=max(w, MIN_SIZE[0]), height=max(h, MIN_SIZE[1]), x=x, y=y)
            break
    return out


class Bridge:
    """What the page can call (``window.pywebview.api``). Attributes starting with _ are
    not exposed."""

    def __init__(self):
        self._ready = threading.Event()
        self._main = None
        self._quit = None

    def ready(self):
        """The page is drawn."""
        self._ready.set()

    def unsaved(self, flag):
        """The deck has unsaved changes: closing asks first."""
        if self._main is not None:
            self._main.confirm_close = bool(flag)

    def quit(self):
        if self._quit is not None:
            self._quit()


def splash_html(palette: Optional[dict] = None, status: str = "Loading the interface…") -> str:
    """The splash: the icon, the name, a status line and a running bar, in the theme's
    colours. Needs nothing from the server."""
    if palette is None:
        try:
            from .ui import themes
            palette = themes.current()
        except Exception:                                     # noqa: BLE001
            palette = {}
    p = {"background": "#100B24", "surface": "#21143E", "border": "#483367",
         "primary": "#9855FF", "secondary": "#35DDEB", "tertiary": "#EF52B5",
         "text": "#F3EAFF", "muted": "#82749F", "error": "#FF5470", **(palette or {})}
    try:
        logo = (ICONS / "icon.svg").read_text()
    except OSError:
        logo = ""
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
html, body {{ margin: 0; height: 100%; background: {p['background']}; overflow: hidden;
  font-family: Inter, -apple-system, "Segoe UI", system-ui, sans-serif; color: {p['text']};
  -webkit-user-select: none; user-select: none; cursor: default; }}
body {{ display: flex; flex-direction: column; align-items: center; justify-content: center;
  gap: 10px; box-sizing: border-box; border: 1px solid {p['border']}; }}
.logo svg {{ width: 88px; height: 88px; display: block; }}
h1 {{ margin: 6px 0 0; font-size: 19px; font-weight: 600; letter-spacing: .02em; }}
#status {{ font-size: 12.5px; color: {p['muted']}; min-height: 1.3em; }}
.bar {{ width: 190px; height: 3px; border-radius: 2px; background: {p['surface']};
  overflow: hidden; position: relative; }}
.bar::after {{ content: ""; position: absolute; top: 0; bottom: 0; width: 40%;
  border-radius: 2px; left: -40%; animation: run 1.1s ease-in-out infinite;
  background: linear-gradient(90deg, {p['secondary']}, {p['primary']}, {p['tertiary']}); }}
@keyframes run {{ to {{ left: 100%; }} }}
#error {{ display: none; max-width: 86%; max-height: 38%; overflow: auto; font-size: 11px;
  white-space: pre-wrap; color: {p['error']}; font-family: ui-monospace, Menlo, Consolas,
  monospace; -webkit-user-select: text; user-select: text; }}
button {{ display: none; font: inherit; font-size: 12.5px; color: {p['text']};
  background: {p['surface']}; border: 1px solid {p['border']}; border-radius: 6px;
  padding: 4px 14px; cursor: pointer; }}
body.failed .bar {{ display: none; }}
body.failed #error, body.failed button {{ display: block; }}
</style></head><body class="pywebview-drag-region">
<div class="logo">{logo}</div><h1>{APP_NAME}</h1>
<div id="status">{status}</div><div class="bar"></div>
<div id="error"></div><button onclick="window.pywebview.api.quit()">Close</button>
<script>
function status(s) {{ document.getElementById("status").textContent = s; }}
function failed(s, detail) {{ status(s); document.body.classList.add("failed");
  document.getElementById("error").textContent = detail; }}
</script></body></html>"""


def _platform_setup() -> None:
    """Before any window: the app's own name and taskbar group."""
    if sys.platform == "darwin":
        try:                      # the app menu reads "MCNP Suite", not "Python"
            from Foundation import NSBundle
            b = NSBundle.mainBundle()
            info = b.localizedInfoDictionary() or b.infoDictionary()
            if info is not None:
                info["CFBundleName"] = APP_NAME
        except Exception:                                     # noqa: BLE001
            pass
        try:                      # the Dock icon from the start (no Python rocket)
            import AppKit
            AppKit.NSApplication.sharedApplication().setApplicationIconImage_(
                AppKit.NSImage.alloc().initByReferencingFile_(str(icon_file("darwin"))))
        except Exception:                                     # noqa: BLE001
            pass
    elif os.name == "nt":
        try:                      # the taskbar shows the window's icon, not python.exe's
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except Exception:                                     # noqa: BLE001
            pass


def veil(window):
    """Make the window, about to be shown, fully transparent (and click-through where the
    toolkit allows), from its ``before_show`` event (the GUI thread). Returns the function
    that makes it opaque again, callable from any thread; None if this backend can't."""
    nw = window.native
    if hasattr(nw, "setAlphaValue_"):                            # macOS (Cocoa)
        from PyObjCTools import AppHelper
        nw.setAlphaValue_(0.0)
        nw.setIgnoresMouseEvents_(True)

        def show():
            nw.setIgnoresMouseEvents_(False)
            nw.setAlphaValue_(1.0)
            nw.makeKeyAndOrderFront_(None)
        return lambda: AppHelper.callAfter(show)
    if hasattr(nw, "Opacity") and hasattr(nw, "Invoke"):         # Windows (WinForms)
        from System import Action
        nw.Opacity = 0.0

        def show():
            nw.Opacity = 1.0
            nw.Activate()
        return lambda: nw.Invoke(Action(show))
    if hasattr(nw, "setWindowOpacity"):                          # Qt
        from qtpy.QtCore import QObject, Signal

        class Post(QObject):                    # made on the GUI thread: a signal from
            run = Signal(object)                # any thread runs the slot there
        post = Post()
        post.run.connect(lambda f: f())
        nw.setWindowOpacity(0.0)

        def show():
            nw.setWindowOpacity(1.0)
            nw.raise_()
            nw.activateWindow()
        unveil = lambda: post.run.emit(show)                     # noqa: E731
        unveil.post = post                      # (kept alive with the function)
        return unveil
    if hasattr(nw, "set_opacity"):                               # GTK
        from gi.repository import GLib
        nw.set_opacity(0.0)

        def show():
            nw.set_opacity(1.0)
            nw.present()
            return False
        return lambda: GLib.idle_add(show)
    return None


def _say(window, js: str) -> None:
    try:
        window.run_js(js)
    except Exception:                                         # noqa: BLE001 - it's gone
        pass


# ============================================================================ launch
def run_desktop(server: Server, debug: bool = False) -> int:
    """The app in a desktop window (pywebview) over ``server``: splash, window, and the server
    stopped when it closes. Returns the exit code."""
    import webview

    from .ui import themes

    webview.settings["ALLOW_DOWNLOADS"] = True        # Save downloads a copy of the deck
    _platform_setup()
    palette = themes.current()
    bridge = Bridge()
    splash = webview.create_window(
        APP_NAME, html=splash_html(palette), width=420, height=280, frameless=True,
        easy_drag=True, resizable=False, on_top=True, focus=True, js_api=bridge,
        background_color=palette.get("background", "#100B24"))
    try:
        screens = [(s.x, s.y, s.width, s.height) for s in webview.screens]
    except Exception:                                         # noqa: BLE001
        screens = []
    geo = plan_geometry(load_geometry(), screens)
    main = webview.create_window(
        APP_NAME, server.url, js_api=bridge, width=geo["width"],
        height=geo["height"], x=geo["x"], y=geo["y"], min_size=MIN_SIZE,
        maximized=geo["maximized"], text_select=True, zoomable=True,
        background_color=palette.get("background", "#FFFFFF"))
    bridge._main = main
    state = {"geo": dict(geo), "code": 0, "up": False, "unveil": None}

    def before_show():
        try:
            state["unveil"] = veil(main)
        except Exception:                                     # noqa: BLE001
            traceback.print_exc()
    main.events.before_show += before_show

    def quit_all():
        for w in (main, splash):
            try:
                w.destroy()
            except Exception:                                 # noqa: BLE001
                pass
    bridge._quit = quit_all

    # the window's place, kept as it changes (read back on the next launch)
    def resized(width, height):
        if not state["geo"].get("maximized"):
            state["geo"].update(width=width, height=height)

    def moved(x, y):
        if not state["geo"].get("maximized"):
            state["geo"].update(x=x, y=y)

    main.events.resized += resized
    main.events.moved += moved
    main.events.maximized += lambda: state["geo"].update(maximized=True)
    main.events.restored += lambda: state["geo"].update(maximized=False)
    main.events.closing += lambda: save_geometry(state["geo"])
    main.events.closed += lambda: threading.Thread(target=server.stop, daemon=True).start()

    def orchestrate():
        state["up"] = True                      # the GUI runs: no browser fallback now
        main.events.shown.wait(timeout=30)
        if state["unveil"] is None:             # (no transparent window here: hide it)
            main.hide()
        times = server.times
        server.imported.wait()
        if not server.error:
            _say(splash, "status('Starting the server…')")
        server.serving.wait()
        if server.error:
            state["code"] = 1
            _say(splash, "failed('The suite could not start.', %s)"
                 % json.dumps(server.error.strip().splitlines()[-1]))
            return
        _say(splash, "status('Drawing the page…')")
        # the page says when it's drawn; if it never does, show it anyway
        main.events.loaded.wait(timeout=60)
        bridge._ready.wait(timeout=READY_TIMEOUT)
        times["drawn"] = time.perf_counter() - server.t0
        if state["unveil"] is not None:
            state["unveil"]()
        else:
            main.show()
        try:
            splash.destroy()
        except Exception:                                     # noqa: BLE001
            pass
        times["shown"] = time.perf_counter() - server.t0
        if debug or os.environ.get("MCNP_SUITE_TIMING"):
            # one write: Qt's own messages, from other threads, must not split the line
            sys.stderr.write("  ".join(f"{k} {v:.2f} s" for k, v in times.items()) + "\n")
        if os.environ.get("MCNP_SUITE_CLOSE_AFTER"):         # (tests: close by itself)
            time.sleep(float(os.environ["MCNP_SUITE_CLOSE_AFTER"]))
            main.destroy()

    # the page's storage (splitter and column sizes) kept between launches; not with Qt,
    # whose backend opens one profile per window on the same folder, and two windows
    # (splash and main) then load nothing
    keep = not str(getattr(webview, "renderer", "") or "").startswith("qt")
    try:
        webview.start(
            orchestrate, debug=debug, private_mode=not keep,
            storage_path=str(user_dir() / "webview") if keep else None,
            icon=str(icon_file()),
            localization={"global.quitConfirmation":
                          "The deck has unsaved changes. Close anyway?",
                          "global.quit": "Close"})
    except Exception as e:                                    # noqa: BLE001
        if not state["up"]:
            raise NoWindow(f"{type(e).__name__}: {e}") from e
        traceback.print_exc()
        state["code"] = 1
    server.stop()
    return state["code"]


class NoWindow(RuntimeError):
    """No desktop window could be opened (no GUI backend for pywebview)."""


def run_browser(server: Server) -> int:
    """No desktop window: serve, and open the page in the default browser."""
    import webbrowser
    server.serving.wait()
    if server.error:
        return 1
    print(f"{APP_NAME}: {server.url}   (Ctrl+C to stop)", file=sys.stderr)
    webbrowser.open(server.url)
    try:
        while server.httpd is not None:
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    server.stop()
    return 0


def main(argv=None) -> None:
    """``python -m mcnp_suite [--debug]``: the suite in its own window (--debug: the web
    inspector)."""
    import argparse
    ap = argparse.ArgumentParser(prog="python -m mcnp_suite",
                                 description=f"{APP_NAME} in its own window")
    ap.add_argument("--debug", action="store_true", help="allow the web inspector")
    a = ap.parse_args(argv)
    server = Server(reserve_socket()).start()          # first: the import runs meanwhile
    try:
        import webview  # noqa: F401
    except ImportError:
        print("pywebview isn't installed (pip install pywebview): opening the browser.",
              file=sys.stderr)
        code = run_browser(server)
    else:
        try:
            code = run_desktop(server, debug=a.debug)
        except NoWindow as e:
            print(f"No desktop window ({e}): opening the browser.", file=sys.stderr)
            code = run_browser(server)
    sys.stdout.flush()
    sys.stderr.flush()
    # end now: job threads (meshing, OpenCASCADE, a solve) can't be interrupted, and the
    # window being closed means the suite is done
    os._exit(code)
