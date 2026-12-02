"""The desktop launcher: socket, server, window placement, splash, bridge, icons, and
(where pywebview has a GUI backend here) a whole launch: splash, window, close, exit."""
import importlib.util
import os
import re
import socket
import subprocess
import sys
import urllib.request
from pathlib import Path

import pytest

from mcnp_suite import desktop as D


def _free() -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", D.PORT)) != 0


def test_reserve_prefers_its_port_and_falls_back():
    a = D.reserve_socket()
    try:
        assert a.getsockname()[1] == D.PORT or not _free()
        b = D.reserve_socket()                   # taken: any free port
        assert b.getsockname()[1] not in (0, a.getsockname()[1])
        b.close()
    finally:
        a.close()


def test_server_serves_on_the_reserved_socket_and_stops_once():
    srv = D.Server(D.reserve_socket(0)).start()
    assert srv.serving.wait(60) and srv.error is None
    with urllib.request.urlopen(srv.url, timeout=30) as r:
        assert r.status == 200 and b"react-entry-point" in r.read()
    port = srv.port
    srv.stop()
    srv.stop()                                   # a second stop is harmless
    with socket.socket() as s:
        assert s.connect_ex(("127.0.0.1", port)) != 0
    assert set(srv.times) == {"imported", "serving"}


def test_requests_made_before_the_server_is_up_wait_for_it():
    """The window asks for the page as soon as it exists; the socket queues the request."""
    import threading
    sock = D.reserve_socket(0)
    url = f"http://127.0.0.1:{sock.getsockname()[1]}/"
    got = {}
    t = threading.Thread(target=lambda: got.update(
        status=urllib.request.urlopen(url, timeout=60).status))
    t.start()                                    # before the server thread even starts
    srv = D.Server(sock).start()
    t.join(60)
    srv.stop()
    assert got.get("status") == 200


def test_geometry_plans():
    screens = [(0, 0, 1920, 1080)]
    g = D.plan_geometry({}, screens)
    assert (g["width"], g["height"], g["x"], g["y"]) == (1632, 918, None, None)
    g = D.plan_geometry({"width": 1200, "height": 800, "x": 100, "y": 50}, screens)
    assert (g["width"], g["height"], g["x"], g["y"]) == (1200, 800, 100, 50)
    g = D.plan_geometry({"width": 1200, "height": 800, "x": 3000, "y": 50}, screens)
    assert g["x"] is None                        # its screen is gone: centred
    g = D.plan_geometry({"width": 300, "height": 200, "x": 0, "y": 0, "maximized": True},
                        screens)
    assert g["maximized"] and (g["width"], g["height"]) == D.MIN_SIZE
    two = [(0, 0, 1440, 900), (1440, 0, 2560, 1440)]
    assert D.plan_geometry({"width": 1600, "height": 1000, "x": 1600, "y": 100}, two)["x"] \
        == 1600                                  # on the second screen


def test_geometry_round_trip(tmp_path, monkeypatch):
    monkeypatch.setenv("MCNP_SUITE_LIBRARY", str(tmp_path))
    assert D.load_geometry() == {}
    D.save_geometry({"width": 1000, "height": 700, "x": 5, "y": 6, "maximized": False})
    assert D.load_geometry()["width"] == 1000


def test_icons_per_platform():
    assert D.icon_file("win32").suffix == ".ico"
    assert D.icon_file("darwin").name == "icon-macos.png"
    assert D.icon_file("linux").name == "icon.png"
    for p in ("win32", "darwin", "linux"):
        assert D.icon_file(p).is_file()
    assert (D.HERE / "assets" / "favicon.ico").is_file()


def test_splash_takes_the_theme():
    html = D.splash_html({"background": "#123456", "primary": "#abcdef"}, status="Hello")
    assert "#123456" in html and "#abcdef" in html and "Hello" in html
    assert "<svg" in html and "function failed" in html and D.APP_NAME in html


def test_bridge():
    class W:
        confirm_close = False
    b, w, quits = D.Bridge(), W(), []
    b._main, b._quit = w, lambda: quits.append(1)
    b.unsaved(True)
    assert w.confirm_close is True
    b.unsaved(False)
    assert w.confirm_close is False
    b.ready()
    assert b._ready.is_set()
    b.quit()
    assert quits == [1]
    public = [k for k in vars(b) if not k.startswith("_")]
    assert public == []                          # nothing but the methods is exposed


def test_veil_without_a_known_toolkit():
    class W:
        native = object()
    assert D.veil(W()) is None


def test_browser_fallback(monkeypatch):
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda url: opened.append(url))
    srv = D.Server(D.reserve_socket(0)).start()
    import threading
    t = threading.Thread(target=lambda: opened.append(D.run_browser(srv)))
    t.start()
    srv.serving.wait(60)
    import time
    for _ in range(100):
        if opened:
            break
        time.sleep(0.05)
    srv.stop()
    t.join(10)
    assert opened[0] == srv.url and opened[-1] == 0


HAS_GUI = (importlib.util.find_spec("webview") is not None
           and importlib.util.find_spec("qtpy") is not None and sys.platform == "linux")


@pytest.mark.skipif(not HAS_GUI, reason="needs pywebview with its Qt backend")
def test_a_whole_launch(tmp_path):
    """Splash, the window drawn and shown, closed: the server stops and the process
    ends. Headless (Qt offscreen, software WebGL)."""
    env = dict(os.environ, MCNP_SUITE_LIBRARY=str(tmp_path), MCNP_SUITE_TIMING="1",
               MCNP_SUITE_CLOSE_AFTER="0.3", QT_QPA_PLATFORM="offscreen",
               QTWEBENGINE_CHROMIUM_FLAGS="--no-sandbox --ignore-gpu-blocklist "
               "--use-gl=angle --use-angle=swiftshader --enable-unsafe-swiftshader",
               PYTHONPATH=str(Path(__file__).resolve().parents[1]))
    r = subprocess.run([sys.executable, "-m", "mcnp_suite"], env=env, capture_output=True,
                       text=True, timeout=180)
    assert r.returncode == 0, r.stderr[-3000:]
    line = [ln for ln in r.stderr.splitlines() if ln.startswith("imported")]
    assert line, r.stderr[-3000:]
    times = {k: float(v) for k, v in re.findall(r"(\w+) ([\d.]+) s", line[0])}
    assert times["drawn"] < D.READY_TIMEOUT + 30          # the page said it was drawn
    assert (tmp_path / "desktop.json").is_file()
    with socket.socket() as s:
        assert s.connect_ex(("127.0.0.1", D.PORT)) != 0 or not _free()
