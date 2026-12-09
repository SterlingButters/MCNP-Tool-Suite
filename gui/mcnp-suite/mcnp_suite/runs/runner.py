"""Running the editor's deck with MCNP on this computer (on a cluster: ``runs.cluster``).

The Run tab keeps the settings (``settings.json``): the MCNP executable (also used by the
plotter's source points) and environment variables for MCNP. A run here is the command in
the deck's folder, with those variables. Its cross sections are the xsdir the suite reads
(Data tab): named on the execution line (xsdir=…) with its folder as DATAPATH, where MCNP
finds it and the tables it lists (manual, Appendix B), unless the environment variables set
DATAPATH themselves.

The files a run needs (``needed``) are found from the deck: the input itself, EMBED mesh
files (MGEOIN=), READ FILE= inputs, the weight windows a WWP card reads (the VR tab's
file, else ``wwinp``) and the surface source an SSR card reads (the file the Source tab
wrote, else ``rssa``). Execution-line names go in ``{files}``: wwinp=… rssa=… for files
that don't have MCNP's default name.

Command placeholders: {mcnp} {input} {stem} {files} {folder}.

    needed(text, deck_path, ww_path=None) -> [Needed]
    command(template, ...) -> str
    data(xsdir_path, env) -> (datapath, Needed) | (None, None)
    run_local(job, command, folder, env, datapath)
    tools(), show(argv), _host(cfg), _remote_path(path)   (ssh / scp for runs.cluster)
"""
from __future__ import annotations

import os
import re
import shlex
import signal
import subprocess
import threading
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

LOCAL_DEFAULT = "{mcnp} i={input} n={stem}. {files}"
KEEP_LINES = 400


@dataclass
class Needed:
    role: str                 # input | mesh | read | wwinp | rssa
    path: str                 # absolute (local) path
    arg: str = ""             # execution-line entry, e.g. "wwinp=windows.ww"

    @property
    def name(self) -> str:
        return os.path.basename(self.path)

    @property
    def exists(self) -> bool:
        return os.path.isfile(self.path)


ROLE_LABELS = {"input": "the deck", "mesh": "unstructured mesh (EMBED)",
               "read": "READ input", "wwinp": "weight windows (WWP)",
               "rssa": "surface source (SSR)", "xsdir": "cross sections (Data tab)"}


def data(xsdir_path: Optional[str], env: Optional[Dict[str, str]] = None):
    """A run here's cross sections: (its DATAPATH, the xsdir as a needed file with
    ``xsdir=<name>``) for the xsdir the suite reads; (None, None) when there is none or the
    environment variables set DATAPATH (then MCNP goes by those)."""
    if not xsdir_path or "DATAPATH" in (env or {}):
        return None, None
    p = os.path.abspath(os.path.expanduser(xsdir_path))
    return os.path.dirname(p), Needed("xsdir", p, "xsdir=" + shlex.quote(os.path.basename(p)))


# ============================================================================ the files
def needed(text: str, deck_path: Optional[str], ww_path: Optional[str] = None) -> List[Needed]:
    """The files the run reads, the deck first."""
    from . import wwgen
    text = text or ""
    folder = os.path.dirname(os.path.abspath(deck_path)) if deck_path else os.getcwd()

    def here(name: str) -> str:
        p = os.path.expanduser(name)
        return p if os.path.isabs(p) else os.path.normpath(os.path.join(folder, p))

    out: List[Needed] = [Needed("input", os.path.abspath(deck_path) if deck_path else "")]
    seen = set()
    for m in re.finditer(r"(?im)^ {0,4}embed\d+\b(.*(?:\n {5,}.*)*)", text):
        g = re.search(r"(?i)\bmgeoin\s*=\s*(\S+)", m.group(1))
        if g and g.group(1) not in seen:
            seen.add(g.group(1))
            out.append(Needed("mesh", here(g.group(1))))
    for m in re.finditer(r"(?im)^ {0,4}read\b.*?\bfile\s*=\s*(\S+)", text):
        if m.group(1) not in seen:
            seen.add(m.group(1))
            out.append(Needed("read", here(m.group(1))))
    if wwgen.linked(text):
        p = os.path.abspath(os.path.expanduser(ww_path)) if ww_path else here("wwinp")
        out.append(Needed("wwinp", p, "" if os.path.basename(p) == "wwinp"
                          else f"wwinp={os.path.basename(p)}"))
    if re.search(r"(?im)^ {0,4}ssr\b", text):
        from ..source.arbitrary import MARK
        g = re.search(rf"(?im)^c {re.escape(MARK)}: (\S+)", text)
        p = here(g.group(1)) if g else here("rssa")
        out.append(Needed("rssa", p, "" if os.path.basename(p) == "rssa"
                          else f"rssa={os.path.basename(p)}"))
    return out


# ============================================================================ commands
def command(template: str, mcnp: str, files: Sequence[Needed], folder: str = "") -> str:
    """The run's command from its template: {mcnp}, {input}, {stem}, {files}, {folder} filled
    in (quoted for a shell)."""
    deck = next((f for f in files if f.role == "input"), None)
    name = deck.name if deck else "deck.i"
    stem = os.path.splitext(name)[0]
    args = " ".join(f.arg for f in files if f.arg)
    out = (template or "").format_map(_Keep(mcnp=shlex.quote(mcnp) if mcnp else "mcnp6",
                                            input=shlex.quote(name), stem=shlex.quote(stem),
                                            files=args, folder=shlex.quote(folder)))
    return " ".join(out.split())


class _Keep(dict):
    def __missing__(self, key):                   # an unknown {x} stays as it was
        return "{" + key + "}"


def _host(remote: Dict) -> tuple:
    host = (remote.get("host") or "").strip()
    port = None
    m = re.fullmatch(r"(.+):(\d+)", host)
    if m:
        host, port = m.group(1), m.group(2)
    user = (remote.get("user") or "").strip()
    if not host:
        raise ValueError("give the server's host name")
    return (f"{user}@{host}" if user else host), port


def tools() -> tuple:
    """ssh and scp (``$MCNP_SUITE_SSH`` / ``$MCNP_SUITE_SCP`` stand in for them in tests)."""
    return (os.environ.get("MCNP_SUITE_SSH") or "ssh", os.environ.get("MCNP_SUITE_SCP") or "scp")


def _remote_path(folder: str) -> str:
    """Quoted for the remote shell, a leading ~ left to it."""
    if folder.startswith("~/"):
        return "~/" + shlex.quote(folder[2:])
    return shlex.quote(folder)


def show(argv: Sequence[str]) -> str:
    """A command line as a shell would take it."""
    return " ".join(shlex.quote(a) for a in argv)


def check_env(rows: Sequence[Dict]) -> Dict[str, str]:
    """{name: value} from the table's rows (blank names skipped)."""
    out = {}
    for r in rows or []:
        k = (r.get("name") or "").strip()
        if not k:
            continue
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k):
            raise ValueError(f"'{k}' is not a variable name (letters, digits, _)")
        out[k] = str(r.get("value") or "")
    return out


# ============================================================================ running
def _env(extra: Dict[str, str], datapath: Optional[str]) -> Dict[str, str]:
    env = dict(os.environ)
    if datapath:
        env["DATAPATH"] = datapath
    env.update({k: os.path.expandvars(v) for k, v in (extra or {}).items()})
    return env


def _stream(job, argv, cwd=None, env=None, shell=False) -> int:
    """Run, the output going to the job's lines as it comes; a cancelled job's process
    group is stopped."""
    from ..jobs import Cancelled
    p = subprocess.Popen(argv, cwd=cwd, env=env, shell=shell, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, errors="replace",
                         start_new_session=True)
    stop = threading.Event()

    def watch():
        while not stop.wait(0.3):
            if job._cancel.is_set():
                _kill(p)
                return

    threading.Thread(target=watch, daemon=True).start()
    try:
        for line in p.stdout:
            job.lines.append(line.rstrip("\n"))
            del job.lines[:-KEEP_LINES]
        rc = p.wait()
    finally:
        stop.set()
    if job._cancel.is_set():
        raise Cancelled()
    return rc


def _kill(p) -> None:
    try:
        os.killpg(p.pid, signal.SIGTERM)
    except (OSError, ProcessLookupError):
        pass


def run_local(job, cmd: str, folder: str, env: Dict[str, str], datapath: Optional[str]) -> dict:
    """Run ``cmd`` in ``folder`` here, its output into the job's log; returns where it ran."""
    job.log(f"$ cd {folder}")
    job.log(f"$ {cmd}")
    rc = _stream(job, cmd, cwd=folder, env=_env(env, datapath), shell=True)
    if rc:
        raise RuntimeError(f"the command ended with code {rc}")
    return {"where": "local", "folder": folder}
