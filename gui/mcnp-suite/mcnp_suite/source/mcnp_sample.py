"""MCNP's own source points: the deck run by MCNP with its source sampled and nothing else.

Only MCNP draws MCNP's points (the order in which it spends random numbers on the source
variables is internal, §5.8.1), so the suite asks MCNP: a copy of the deck with

    NPS n                           histories 1 … n (RAND kept: GEN, SEED, STRIDE, HIST)
    PTRAC FILE=HDF5 EVENT=SRC       the source event of every history (Appendix D.3.7)
    CUT:p t                         every particle killed once it has moved (t just past
                                    the latest source time), so no transport to speak of

is run in a scratch folder whose files link to the deck's folder (mesh, READ, SSR and
weight-window files are found as in a real run), and the source events are read from the
PTRAC file. A history's random numbers start from its own seed (RAND, §2.11), so these are
exactly the source particles the full run starts with; the time cutoff only changes what
happens after them. The run's other cards (NPS, CTME, STOP, PTRAC) are dropped.

    find_mcnp(setting) -> (path | None, how)
    source_deck(text, n) -> text
    run(job, text, n, folder, exe, xsdir_path) -> SourceSample
"""
from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Optional, Tuple

import numpy as np

from ..deck import cardio
from . import sdef
from .sampling import SourceError, SourceSample

NAMES = ("mcnp6", "mcnp6.3", "mcnp6.2", "mcnp6.exe", "mcnp6.3.exe", "mcnp")
TIMEOUT = 900                                  # s
H5_PARTICLES = {"NEUTRON": "n", "PHOTON": "p", "ELECTRON": "e", "MU_MINUS": "|",
                "ANEUTRON": "q", "NU_E": "u", "NU_M": "v", "POSITRON": "f", "PROTON": "h",
                "LAMBDA0": "l", "SIGMA_PLUS": "+", "SIGMA_MINUS": "-", "XI0": "x",
                "XI_MINUS": "y", "OMEGA_MINUS": "o", "MU_PLUS": "!", "ANU_E": "<",
                "ANU_M": ">", "APROTON": "g", "PI_PLUS": "/", "PI_ZERO": "z", "K_PLUS": "k",
                "K0_SHORT": "%", "K0_LONG": "^", "ALAMBDA0": "b", "ASIGMA_PLUS": "_",
                "ASIGMA_MINUS": "~", "AXI0": "c", "XI_PLUS": "w", "AOMEGA_MINUS": "@",
                "DEUTERON": "d", "TRITON": "t", "HELION": "s", "ALPHA": "a", "PI_MINUS": "*",
                "K_MINUS": "?", "HEAVY_ION": "#"}


# ============================================================================ the executable
def find_mcnp(setting: Optional[str] = None) -> Tuple[Optional[str], str]:
    """The MCNP executable: the suite's setting, else $MCNP_SUITE_MCNP, else the first of
    mcnp6 / mcnp6.3 / … on the PATH. Returns (path or None, where it came from)."""
    for value, how in ((setting, "set in the suite"),
                       (os.environ.get("MCNP_SUITE_MCNP"), "$MCNP_SUITE_MCNP")):
        if value:
            p = shutil.which(os.path.expanduser(value)) or (
                os.path.expanduser(value) if os.path.isfile(os.path.expanduser(value)) else None)
            if p:
                return p, how
            return None, f"{how}: {value} is not an executable file"
    for name in NAMES:
        p = shutil.which(name)
        if p:
            return p, "found on the PATH"
    return None, "no MCNP executable on the PATH"


# ============================================================================ the deck
def _max_time(src: sdef.Source) -> Optional[float]:
    """The latest time the source can give (shakes), None when unbounded or unknown."""
    s = src.vars.get("TME")
    if s is None:
        return 0.0
    if s.kind == "value":
        return float(s.value)
    nums = []
    for n, var in src.serves.items():
        if var != "TME":
            continue
        d = src.dists.get(n)
        if d is None:
            continue
        if d.has_ds:
            if d.ds_opt in ("H", "L"):
                nums += [float(x) for x in sdef.read_numbers(d.ds, "", [])]
            elif d.ds_opt == "T":
                nums += [float(x) for x in sdef.read_numbers(d.ds[1::2], "", [])]
            continue
        if d.has_si and d.si_opt in ("H", "A", "L"):
            nums += [float(x) for x in sdef.read_numbers(d.si, "", [])]
        elif d.sp_fn:
            f, p = d.sp_fn
            if f == -7:
                nums.append(150.0 * float(p[0]))
            elif f == -41:
                nums.append(float(p[1]) + 8.0 * float(p[0]))
            else:
                return None
    if s.kind == "embedded" and s.chain:
        d = src.dists.get(s.chain[-1])
        if d is not None and d.has_si:
            return max(float(x) for x in sdef.read_numbers(d.si, "", []))
    return max(nums) if nums else None


def source_deck(text: str, n: int) -> str:
    """The deck MCNP runs for its source points (see the module notes)."""
    src = sdef.read(text)
    if src.kcode:
        raise SourceError("a KCODE problem starts from fission sites, not from an SDEF "
                          "source: MCNP's source points are drawn for fixed-source decks")
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    if re.match(r"(?i)^\s*continue\b", first):
        raise SourceError("a CONTINUE deck has no source of its own")
    out = text
    for head in ("NPS", "CTME", "STOP", "PTRAC"):
        while cardio.get(out, head) is not None:
            out = cardio.put(out, head, None)
    out = cardio.put(out, "NPS", [str(int(n))])
    out = cardio.put(out, "PTRAC", ["FILE=HDF5", "EVENT=SRC"])
    tmax = _max_time(src)
    if tmax is not None:
        cut = f"{tmax + max(1e-6, 1e-9 * abs(tmax)):.9g}"
        mode = src.mode or ["n"]
        cards = cardio.data_cards(out)
        for p in mode:
            if p.startswith("#"):
                continue
            head = f"CUT:{p}"
            cur = cards.get(cardio.norm_head(head))
            toks = list(cur.tokens) if cur is not None else []
            toks = cardio.expand(toks)
            toks = [cut] + toks[1:]
            out = cardio.put(out, head, toks)
    return out


# ============================================================================ running it
def _link_folder(folder: Optional[str], into: Path) -> None:
    """The deck's folder's files, linked (or copied, when links aren't allowed) next to
    the scratch deck, so the files it names are found."""
    if not folder or not os.path.isdir(folder):
        return
    for entry in os.scandir(folder):
        if not entry.is_file():
            continue
        dst = into / entry.name
        if dst.exists():
            continue
        try:
            os.symlink(entry.path, dst)
        except OSError:
            if entry.stat().st_size < 200e6:
                shutil.copy2(entry.path, dst)


def _fatal(out_dir: Path, stdout: str) -> str:
    lines = []
    for p in sorted(out_dir.glob("srcpts.o*")):
        try:
            lines += p.read_text(errors="replace").splitlines()
        except OSError:
            pass
    lines += stdout.splitlines()
    bad = [ln.strip() for ln in lines if re.search(r"fatal error|bad trouble|error:", ln, re.I)]
    return "; ".join(dict.fromkeys(bad[:4])) or (stdout.strip().splitlines() or ["no output"])[-1]


def run(job, text: str, n: int, folder: Optional[str], exe: str,
        xsdir_path: Optional[str] = None) -> SourceSample:
    """Run MCNP on the source-only deck and read its source events (cross sections: the
    xsdir the suite reads, as for a run in the Run tab, ``runner.data``)."""
    deck_text = source_deck(text, n)
    tmp = Path(tempfile.mkdtemp(prefix="mcnp-suite-src-"))
    try:
        _link_folder(folder, tmp)
        name = "srcpts"
        (tmp / f"{name}.i").write_text(deck_text)
        for p in tmp.glob(f"{name}*"):
            if p.name != f"{name}.i":
                p.unlink()
        from .. import settings
        from ..runs import runner
        env = dict(os.environ)
        datapath, xs = runner.data(xsdir_path, settings.get("env"))
        if datapath:
            env["DATAPATH"] = datapath
        # the Run tab's environment variables, as for a real run
        env.update({k: os.path.expandvars(str(v))
                    for k, v in (settings.get("env") or {}).items() if k})
        cmd = [exe, f"i={name}.i", f"n={name}."] + ([f"xsdir={xs.name}"] if xs else [])
        job.log(f"running {os.path.basename(exe)} for {n:,} source particles…")
        log_path = tmp / f"{name}.stdout"
        with open(log_path, "w") as log:
            proc = subprocess.Popen(cmd, cwd=tmp, env=env, stdout=log,
                                    stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                    start_new_session=(os.name != "nt"))
            t0 = time.time()
            while proc.poll() is None:
                try:
                    job.log("")                       # raises Cancelled when asked
                except Exception:
                    _kill(proc)
                    raise
                if time.time() - t0 > TIMEOUT:
                    _kill(proc)
                    raise SourceError(f"MCNP did not finish in {TIMEOUT} s")
                time.sleep(0.2)
        stdout = log_path.read_text(errors="replace")
        h5 = _ptrac_file(tmp)
        if h5 is None:
            raise SourceError("MCNP wrote no PTRAC file: " + _fatal(tmp, stdout))
        return read_source(h5, n)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _kill(proc) -> None:
    try:
        if os.name != "nt":
            os.killpg(proc.pid, signal.SIGTERM)
        else:
            proc.terminate()
        proc.wait(5)
    except Exception:                                   # noqa: BLE001
        try:
            proc.kill()
        except Exception:                               # noqa: BLE001
            pass


def _ptrac_file(folder: Path) -> Optional[Path]:
    from mcnpviz import h5io
    for p in sorted(folder.glob("*.h5")) + sorted(folder.glob("*p")):
        if p.is_symlink():
            continue
        try:
            if h5io.kind(str(p)) == "ptrac":
                return p
        except Exception:                               # noqa: BLE001 - not HDF5
            continue
    return None


def read_source(path, n: Optional[int] = None) -> SourceSample:
    """Source events of an HDF5 PTRAC file (Table D.10), in history order."""
    from mcnpviz import h5io
    pt = h5io.read_ptrac(str(path))
    ev = pt.events.get("source")
    if ev is None or not getattr(ev, "size", 0):
        raise SourceError("the PTRAC file has no source events")
    order = np.argsort(ev["nps"], kind="stable")
    ev = ev[order]
    if n is not None:
        hist = np.unique(ev["nps"])[:int(n)]
        ev = ev[np.isin(ev["nps"], hist)]
    names = dict(pt.particle_names)
    par = np.array([H5_PARTICLES.get(str(names.get(int(t), "")).upper(), str(t))
                    for t in ev["particle_type"]], object)
    fld = ev.dtype.names
    uvw = np.column_stack([ev[k] for k in ("u", "v", "w")]) if "u" in fld else \
        np.full((ev.size, 3), np.nan)
    wgt = np.asarray(ev["weight"], float) if "weight" in fld else np.ones(ev.size)
    return SourceSample(np.column_stack([ev["x"], ev["y"], ev["z"]]).astype(float),
                        uvw.astype(float), np.asarray(ev["energy"], float),
                        np.asarray(ev["time"], float), wgt, par, origin="mcnp",
                        nps=np.asarray(ev["nps"], np.int64))
