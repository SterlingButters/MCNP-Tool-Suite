"""Browser tests of the running app (Playwright + Chromium).

    pip install pytest playwright && playwright install chromium
    pytest tests/gui                    # starts the app on a free port, headless

The server runs with ``sys.executable`` (override with MCNP_SUITE_PYTHON) and a throw-away
library ($MCNP_SUITE_LIBRARY) and project folder, so nothing of yours is touched.

Every test fails if, while it ran, a callback answered with an HTTP error, the page threw,
or the console logged an error (React's defaultProps deprecation notices excepted).
"""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

playwright = pytest.importorskip("playwright.sync_api")

ROOT = Path(__file__).resolve().parents[2]            # gui/mcnp-suite
NOISE = ("defaultProps", "componentWillReceiveProps", "componentWillMount", "findDOMNode")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def workdir(tmp_path_factory):
    d = tmp_path_factory.mktemp("gui")
    (d / "lib").mkdir()
    proj = d / "project"
    proj.mkdir()
    deck = (ROOT / "tests" / "gui" / "data" / "sphere.i").read_text()
    (proj / "sphere.i").write_text(deck)
    (proj / "slab.i").write_text(deck.replace("Sphere test deck", "Slab test deck"))
    (proj / "sphere.io").write_text("1mcnp     version 6.3.0     ld=02/14/24   probid =  11/12/26\n"
                                    + "\n".join(f"{n:10d}-       {ln}"
                                                for n, ln in enumerate(deck.splitlines(), 1))
                                    + "\n print table 10\n")
    (proj / "notes.txt").write_text("not a deck\n")
    um = d / "umproject"                       # a deck holding an unstructured mesh
    um.mkdir()
    for f in ("um_deck.i", "um_part.inp"):
        shutil.copy(ROOT / "tests" / "gui" / "data" / f, um / f)
    run = d / "run"
    shutil.copytree(ROOT / "tests" / "data" / "mcnptools", run)
    _ww_run(d / "wwrun")
    _kcode_run(d / "kcoderun")
    return d


WW_DECK = """Point source in water
1  1 -1.0  -1   imp:n=1
2  0        1   imp:n=0

1  so  60

mode n
sdef pos=0 0 0 erg=14
m1   1001 2  8016 1
fmesh14:n origin=-50 -50 -50 imesh 50 iints 10 jmesh 50 jints 10 kmesh 50 kints 10
nps  1e6
"""

WW_MESHTAL = r"""
import sys, numpy as np
from mcnp_suite import siblings
siblings.ensure_path()
from mcnpviz import testing
e = np.linspace(-50, 50, 11)
c = 0.5 * (e[1:] + e[:-1])
X, Y, Z = np.meshgrid(c, c, c, indexing="ij")
r = np.sqrt(X**2 + Y**2 + Z**2)
phi = np.exp(-0.1 * r) / (4 * np.pi * r**2)
err = np.minimum(0.02 * np.sqrt(phi.max() / phi), 0.95)
testing.write_meshtal(sys.argv[1], [dict(id=14, particle="neutron", edges=(e, e, e),
                      energy=[0.0, 1e36], mean=phi[None, None], rel_err=err[None, None])])
"""


def _ww_run(folder):
    """A run with a deck and its MESHTAL (point source in water), written by the app's
    Python (it has numpy and mcnpviz)."""
    folder.mkdir()
    (folder / "point.i").write_text(WW_DECK)
    py = os.environ.get("MCNP_SUITE_PYTHON", sys.executable)
    subprocess.run([py, "-c", WW_MESHTAL, str(folder / "meshtal")], cwd=ROOT, check=True)


KCODE_DECK = """bare core
1 1 -2.0 -1 -2 3 imp:n=1 $ core
2 0 1:2:-3 imp:n=0

1 cz 50
2 pz 50
3 pz -50

m1 92235.80c -0.03 1001.80c -0.10 8016.80c -0.87 $ fuel solution
kcode 1000 1 10 50
ksrc 0 0 0
"""

KCODE_RUN = r"""
import os, sys
from mcnp_suite.runs import reactor
folder, deck = sys.argv[1], sys.argv[2]
open(os.path.join(folder, "core.i"), "w").write(reactor.tallies(deck))
"""


def _kcode_mctal() -> str:
    """The MCTAL of the KCODE run: known group constants (as in tests/test_reactor.py)
    and keff 0.98765."""
    phi = (40.0, 100.0)                                 # thermal, fast
    sig = [(2.0, 0.6), (0.08, 0.01), (0.05, 0.002), (0.12, 0.006)] + [(0.1, 0.03)] * 3
    rows = [[a * phi[0], b * phi[1], a * phi[0] + b * phi[1]] for a, b in sig]
    out = ["mcnp       6.3   01/01/26 00:00:00     2          50000        0", " bare core",
           "ntal 2", "    14   24"]
    for tid, comment, mb in ((14, "reactor core flux", [[40.0, 100.0, 140.0]]),
                             (24, "reactor m1", rows)):
        out += [f"tally {tid:>4}    1    0    0", f"     {comment}", "f        1", "    0",
                "d        1", "u        0", "s        0",
                f"m        {len(mb) if len(mb) > 1 else 0}", "c        0", "et       3",
                "  6.25000E-07  1.00000E+02", "t        0", "vals"]
        vals = [f"{v:.6E} 0.0020" for r in mb for v in r]
        out += ["  " + "  ".join(vals[k:k + 4]) for k in range(0, len(vals), 4)]
        out += ["tfc    1       1       1       1       1       1       1       3       1",
                "        50000  1.0E+00  2.0E-03  1.0E+00"]
    out.append("kcode       50      10      19")
    row = [1.0] * 19
    row[11] = 0.98765
    out += ["  " + "  ".join(f"{v:.5E}" for v in row) for _ in range(50)]
    return "\n".join(out) + "\n"


def _kcode_run(folder):
    """A KCODE run: a bare cylinder whose deck has the core tallies (written by the app's
    Python), and its MCTAL."""
    folder.mkdir()
    py = os.environ.get("MCNP_SUITE_PYTHON", sys.executable)
    subprocess.run([py, "-c", KCODE_RUN, str(folder), KCODE_DECK], cwd=ROOT, check=True)
    (folder / "core.im").write_text(_kcode_mctal())


@pytest.fixture(scope="session")
def server(workdir):
    port = _free_port()
    env = {**os.environ, "MCNP_SUITE_LIBRARY": str(workdir / "lib"),
           # nd_manager's profiles (Data › Nuclear data libraries): the test's own
           "XDG_CONFIG_HOME": str(workdir / "config"), "LOCALAPPDATA": str(workdir / "config")}
    # a "cluster" on this machine: ssh / scp stand-ins, its home and its PATH (an mcnp6)
    data = Path(ROOT) / "tests" / "data"
    for n in ("ssh", "scp"):
        link = workdir / n
        if not link.exists():
            os.symlink(data / "fake_cluster.py", link)
    (workdir / "cluster-home").mkdir(exist_ok=True)
    fbin = workdir / "cluster-bin"
    fbin.mkdir(exist_ok=True)
    (fbin / "mcnp6").write_text("#!/bin/sh\necho \"cluster mcnp ran $*\"\n"
                                "echo outp > \"$(echo $2 | sed 's/n=//')o\"\n")
    (fbin / "mcnp6").chmod(0o755)
    env.update(MCNP_SUITE_SSH=str(workdir / "ssh"), MCNP_SUITE_SCP=str(workdir / "scp"),
               FAKE_HOME=str(workdir / "cluster-home"), FAKE_PATH=str(fbin))
    py = os.environ.get("MCNP_SUITE_PYTHON", sys.executable)
    # a stand-in manual (the real one is LANL's, not in the repository): 60 letter pages,
    # named like the 6.3 manual so the shipped contents are used
    pdf = workdir / "LA-UR-26-23119-test-manual.pdf"
    if not pdf.exists():
        subprocess.run([py, "-c",
                        "import sys, matplotlib; matplotlib.use('Agg');"
                        "import matplotlib.pyplot as plt;"
                        "from matplotlib.backends.backend_pdf import PdfPages\n"
                        "with PdfPages(sys.argv[1]) as pp:\n"
                        "  for i in range(1, 61):\n"
                        "    f = plt.figure(figsize=(8.5, 11)); f.text(0.5, 0.5, f'Page {i}',"
                        " ha='center', fontsize=48); pp.savefig(f); plt.close(f)",
                        str(pdf)], check=True)
    env["MCNP_MANUAL"] = str(pdf)
    log = open(workdir / "server.log", "w")
    # MCNP_SUITE_CALLBACK_LOG: every callback request logged (tools/callback_gaps.py)
    hook = ("import sys; sys.path.insert(0, 'tools'); import callback_gaps; "
            f"callback_gaps.install({os.environ['MCNP_SUITE_CALLBACK_LOG']!r}); "
            if os.environ.get("MCNP_SUITE_CALLBACK_LOG") else "")
    proc = subprocess.Popen(
        [py, "-c", hook + f"from mcnp_suite.app import app; app.run(port={port}, debug=True, "
                   "use_reloader=False, dev_tools_disable_version_check=True, "
                   # (callback errors still show as HTTP errors and server tracebacks;
                   # the prop-type checks and the debug menu cost ~3 s per page load,
                   # and the menu covers the panels' bottom-right buttons)
                   "dev_tools_props_check=False, dev_tools_ui=False, "
                   "dev_tools_serve_dev_bundles=False)"], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    url = f"http://127.0.0.1:{port}/"
    for _ in range(120):
        try:
            urllib.request.urlopen(url, timeout=1)
            break
        except OSError:
            if proc.poll() is not None:
                raise RuntimeError((workdir / "server.log").read_text()[-3000:])
            time.sleep(0.5)
    yield {"url": url, "log": workdir / "server.log", "dir": workdir}
    proc.terminate()
    proc.wait(10)


@pytest.fixture(scope="session")
def browser():
    with playwright.sync_playwright() as p:
        b = p.chromium.launch(args=["--use-gl=swiftshader", "--enable-webgl",
                                    "--ignore-gpu-blocklist"])
        yield b
        b.close()


class App:
    """The page plus what went wrong on it."""

    def __init__(self, page, server):
        self.page, self.server, self.errors = page, server, []
        page.on("console", self._console)
        page.on("pageerror", lambda e: self.errors.append(f"page error: {e}"))
        page.on("response", self._response)
        self.dialogs = []
        page.on("dialog", self._dialog)
        self.answer = True

    def _console(self, m):
        if m.type == "error" and not any(n in m.text for n in NOISE):
            self.errors.append(f"console: {m.text[:400]}")

    def _response(self, r):
        if "_dash-update-component" in r.url and r.status >= 400:
            try:
                body = r.text()[:600]
            except Exception:                                  # noqa: BLE001
                body = ""
            self.errors.append(f"callback HTTP {r.status}: {body}")

    def _dialog(self, d):
        self.dialogs.append(d.message)
        d.accept() if self.answer else d.dismiss()

    # ------------------------------------------------------------ helpers
    def wait_idle(self, ms=300, timeout=45000):
        """Until Dash has no callback queued or in flight (then ``ms`` more, and again)."""
        for _ in range(2):              # a callback's output can start the next one
            self.page.wait_for_function(IDLE_JS, timeout=timeout)
            self.page.wait_for_timeout(ms)

    def prop(self, id: str, name: str):
        """A component's prop as Dash holds it (a string id, or a pattern-matching id
        as a dict or its JSON)."""
        return self.page.evaluate(PROP_JS, [id, name])

    def editor_text(self) -> str:
        return self.page.evaluate("() => document.querySelector('.cm-content').cmTile.view"
                                  ".state.doc.toString()")

    def set_editor(self, text: str):
        """Replace the editor's whole text as one user edit."""
        self.page.evaluate("""t => { const v = document.querySelector('.cm-content').cmTile.view;
            v.dispatch({changes: {from: 0, to: v.state.doc.length, insert: t}, userEvent: 'input'}); }""",
                           text)
        self.settle_editor()

    def settle_editor(self):
        """After an edit: the component's debounce (500 ms), then the callbacks it starts."""
        self.page.wait_for_timeout(800)
        self.wait_idle()

    def tab(self, name: str):
        self.page.locator(f'.rail-btn[data-label="{name}"]').click()
        self.wait_idle()

    def side_title(self) -> str:
        return self.page.locator("#side-title").inner_text()

    def load_xsdir(self, path, then: str | None = None):
        """The xsdir the suite reads (Data tab › Nuclear data libraries), then the tab
        ``then`` opened."""
        if self.side_title() != "Data":
            self.tab("Data")
        box = self.page.locator("#xsdir-path")
        box.fill(str(path))
        box.press("Enter")
        self.wait_idle()
        if then:
            self.tab(then)

    def status(self) -> str:
        return self.page.locator("#message").inner_text()

    def box(self, selector: str) -> dict:
        b = self.page.locator(selector).first.bounding_box()
        assert b, f"{selector} is not on screen"
        return b

    def visible(self, selector: str) -> bool:
        return self.page.locator(selector).first.is_visible()

    def pick(self, dropdown_id: str, text: str, exact: bool = False):
        """Choose an option of a dcc.Dropdown (Dash 4: a button + a popover list with a
        search box): search for ``text`` if the list is searchable, then click it."""
        self.page.locator(f"#{dropdown_id}").click()
        pop = self.page.locator(".dash-dropdown-content").last
        pop.wait_for(state="visible", timeout=5000)
        search = pop.locator("input.dash-dropdown-search")
        if search.count() and search.first.is_visible():
            search.first.fill(text)
            self.page.wait_for_timeout(150)
        opts = pop.locator(".dash-dropdown-option")
        if exact:
            target = opts.filter(has=self.page.get_by_text(text, exact=True)).first
        else:
            target = opts.filter(has_text=text).first
        target.click()
        if pop.is_visible():                       # multi-select lists stay open
            self.page.keyboard.press("Escape")
        self.wait_idle()

    def radio(self, id: str, label: str):
        """Click the option labelled ``label`` of a RadioItems / Checklist."""
        self.page.locator(f"#{id} label").filter(has_text=label).first.click()
        self.wait_idle()


IDLE_JS = """() => {
    const s = window.store && window.store.getState();
    if (!s || !s.callbacks) return false;
    const c = s.callbacks;
    return ['requested', 'prioritized', 'blocked', 'executing', 'watched', 'executed', 'stored']
        .every(k => !(c[k] && c[k].length));
}"""

PROP_JS = """([id, name]) => {
    const s = window.store.getState();
    if (typeof id === 'string' && id.startsWith('{')) id = JSON.parse(id);
    if (typeof id === 'object') {               // a pattern-matching id: walk the layout
        const want = JSON.stringify(Object.keys(id).sort().map(k => [k, id[k]]));
        const seen = new Set(), stack = [s.layout];
        while (stack.length) {
            const n = stack.pop();
            if (!n || typeof n !== 'object' || seen.has(n)) continue;
            seen.add(n);
            const i = n.props && n.props.id;
            if (i && typeof i === 'object' &&
                JSON.stringify(Object.keys(i).sort().map(k => [k, i[k]])) === want)
                return n.props[name];
            for (const v of Object.values(n.props || n)) if (v && typeof v === 'object') stack.push(v);
        }
        return undefined;
    }
    const path = s.paths.strs[id];
    if (!path) return undefined;
    let node = s.layout;
    for (const k of path) node = node[k];
    return node.props[name];
}"""


@pytest.fixture
def app(browser, server):
    ctx = browser.new_context(viewport={"width": 1600, "height": 950})
    page = ctx.new_page()
    a = App(page, server)
    start = server["log"].stat().st_size
    page.goto(server["url"])
    page.wait_for_selector(".cm-content", timeout=120000)
    a.wait_idle(250, 120000)            # (a slow machine: the first callbacks take a while)
    yield a
    errs = list(a.errors)
    ctx.close()
    with open(server["log"], encoding="utf-8", errors="replace") as fh:
        fh.seek(start)
        log = fh.read()
    if "Traceback" in log:
        errs.append("server traceback:\n" + log[log.index("Traceback"):][:3000])
    assert not errs, "\n".join(errs)
