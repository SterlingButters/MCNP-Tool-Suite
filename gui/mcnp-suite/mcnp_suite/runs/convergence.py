"""Tally convergence: MCNP's tally fluctuation chart (TFC) and its ten statistical checks.

MCNP judges each tally's TFC bin by ten checks (manual §3.4.x, "Ten statistical checks"):
the mean's behaviour, the relative error (value, decreasing, decreasing as 1/√N), the
variance of the variance (value, decreasing, as 1/N), the figure of merit (constant,
random) and the slope of the high-score tail of the score PDF. Its printed output (OUTP)
has the whole chart (nps, mean, error, VOV, slope, FOM) and the checks' verdicts; MCTAL has
only nps, mean, error and FOM.

    chart_from_mctal(tfc) -> Chart              (n, 4) rows of MCTAL's TFC
    read_outp(path) -> {tally: (Chart, [Check] or None)}
    checks(chart, point=False) -> [Check]        the checks a chart allows (VOV and the
                                                 slope only when the chart has them)

When the OUTP gives the verdicts they are used as MCNP printed them; otherwise the checks
are worked out here from the chart, by the reading of each written next to it (MCNP
doesn't publish its exact trend tests).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np

# (key, what is checked, what MCNP wants)
CHECKS = [
    ("mean", "mean: behaviour", "random"),
    ("re", "relative error: value", "< 0.10"),
    ("re_dec", "relative error: decreasing", "yes"),
    ("re_rate", "relative error: decreasing as 1/√N", "1/√N"),
    ("vov", "variance of the variance: value", "< 0.10"),
    ("vov_dec", "VOV: decreasing", "yes"),
    ("vov_rate", "VOV: decreasing as 1/N", "1/N"),
    ("fom", "figure of merit: value", "constant"),
    ("fom_trend", "figure of merit: behaviour", "random"),
    ("slope", "PDF slope (high scores)", "> 3.00"),
]
RE_LIMIT, RE_LIMIT_POINT, VOV_LIMIT, SLOPE_LIMIT = 0.10, 0.05, 0.10, 3.0
FOM_BAND = 0.10                 # "constant": every last-half FOM within ±10 % of their mean


@dataclass
class Chart:
    nps: np.ndarray
    mean: np.ndarray
    error: np.ndarray
    fom: np.ndarray
    vov: Optional[np.ndarray] = None
    slope: Optional[np.ndarray] = None
    source: str = "MCTAL"


@dataclass
class Check:
    key: str
    label: str
    desired: str
    observed: str = ""
    passed: Optional[bool] = None       # None: can't be told from what was read
    how: str = ""                       # how it was judged (ours) or "MCNP"


def chart_from_mctal(tfc) -> Optional[Chart]:
    a = np.asarray(tfc, float).reshape(-1, 4)
    if not a.shape[0]:
        return None
    return Chart(a[:, 0], a[:, 1], a[:, 2], a[:, 3])


# ------------------------------------------------------------------ OUTP
_NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_CHECK_HEAD = re.compile(r"results of 10 statistical checks .*? tally\s+(\d+)", re.I)


def _f(tok: str) -> float:
    try:
        return float(tok)
    except ValueError:
        # Fortran drops the E of three-digit exponents (1.2345-100)
        m = re.match(r"^([-+]?\d*\.?\d+)([-+]\d+)$", tok)
        return float(f"{m.group(1)}e{m.group(2)}") if m else float("nan")


def read_outp(path: str) -> Dict[int, Tuple[Chart, Optional[List[Check]]]]:
    """Each tally's fluctuation chart and MCNP's verdicts from an OUTP file."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return {}
    charts: Dict[int, Dict[str, list]] = {}
    i, n = 0, len(lines)
    while i < n:
        if "tally fluctuation charts" not in lines[i].lower():
            i += 1
            continue
        i += 1
        while i < n:                                     # blocks of tallies side by side
            while i < n and not re.search(r"\btally\s+\d+", lines[i], re.I):
                if lines[i].strip().startswith("*") or "statistical checks" in lines[i]:
                    break
                i += 1
            if i >= n or not re.search(r"\btally\s+\d+", lines[i], re.I) or \
                    "statistical checks" in lines[i]:
                break
            ids = [int(x) for x in re.findall(r"\btally\s+(\d+)", lines[i], re.I)]
            i += 1
            while i < n and "nps" not in lines[i].lower():
                i += 1
            i += 1
            for t in ids:
                charts.setdefault(t, {k: [] for k in ("nps", "mean", "error", "vov", "slope",
                                                      "fom")})
            while i < n:
                tok = lines[i].split()
                if not tok or not re.fullmatch(r"\d+", tok[0]) or \
                        len(tok) != 1 + 5 * len(ids):
                    break
                vals = tok[1:]
                for k, t in enumerate(ids):
                    c = charts[t]
                    m, e, v, s, f = (_f(x) for x in vals[5 * k:5 * k + 5])
                    c["nps"].append(float(tok[0]))
                    c["mean"].append(m)
                    c["error"].append(e)
                    c["vov"].append(v)
                    c["slope"].append(s)
                    c["fom"].append(f)
                i += 1
    verdicts: Dict[int, List[Check]] = {}
    for j, ln in enumerate(lines):
        m = _CHECK_HEAD.search(ln)
        if not m:
            continue
        t = int(m.group(1))
        rows = {}
        for k in range(j + 1, min(j + 14, n)):
            tok = lines[k].split()
            if tok and tok[0].lower() in ("desired", "observed", "passed?"):
                rows[tok[0].lower()] = tok[1:]
        if all(len(rows.get(r, [])) == 10 for r in ("desired", "observed", "passed?")):
            verdicts[t] = [Check(key, label, rows["desired"][q], rows["observed"][q],
                                 rows["passed?"][q].lower() == "yes", "MCNP")
                           for q, (key, label, _) in enumerate(CHECKS)]
    out = {}
    for t, c in charts.items():
        if not c["nps"]:
            continue
        arr = {k: np.asarray(v, float) for k, v in c.items()}
        out[t] = (Chart(arr["nps"], arr["mean"], arr["error"], arr["fom"], arr["vov"],
                        arr["slope"], "OUTP"), verdicts.get(t))
    for t, v in verdicts.items():
        if t not in out:
            out[t] = (None, v)
    return out


# ------------------------------------------------------------------ our checks
def _last_half(c: Chart) -> np.ndarray:
    return c.nps >= 0.5 * c.nps[-1]


def _trend(x: np.ndarray) -> Optional[bool]:
    """True when x goes one way only (a trend), False when it turns, None if too short."""
    d = np.diff(x)
    d = d[d != 0]
    if d.size < 2:
        return None
    return bool(np.all(d > 0) or np.all(d < 0))


def _rate(nps, y) -> Optional[float]:
    ok = (nps > 0) & (y > 0)
    if ok.sum() < 3:
        return None
    return float(np.polyfit(np.log(nps[ok]), np.log(y[ok]), 1)[0])


def checks(c: Chart, point: bool = False) -> List[Check]:
    """The ten checks from a chart, as far as it goes (MCTAL: no VOV, no slope)."""
    h = _last_half(c)
    out = {k: Check(k, lab, des) for k, lab, des in CHECKS}
    lim = RE_LIMIT_POINT if point else RE_LIMIT
    out["re"].desired = f"< {lim:.2f}"
    # 1: mean
    tr = _trend(c.mean[h])
    out["mean"].observed = {None: "too few points", True: "trend", False: "random"}[tr]
    out["mean"].passed = None if tr is None else not tr
    out["mean"].how = "no rise or fall all through the last half"
    # 2-4: relative error
    e = c.error[-1]
    out["re"].observed, out["re"].passed = f"{e:.4f}", bool(0 < e < lim)
    out["re"].how = "at the last point"
    d = np.diff(c.error[h])
    if d.size:
        out["re_dec"].passed = bool(np.all(d <= 0))
        out["re_dec"].observed = "yes" if out["re_dec"].passed else "no"
    out["re_dec"].how = "never rising in the last half"
    r = _rate(c.nps[h], c.error[h])
    if r is not None:
        out["re_rate"].observed = f"N^{r:.2f}"
        out["re_rate"].passed = bool(-0.65 <= r <= -0.35)
    out["re_rate"].how = "log-log slope in the last half within −0.5 ± 0.15"
    # 5-7: VOV
    if c.vov is not None and np.isfinite(c.vov).any():
        v = c.vov[-1]
        out["vov"].observed, out["vov"].passed = f"{v:.4f}", bool(v < VOV_LIMIT)
        dv = np.diff(c.vov[h])
        if dv.size:
            out["vov_dec"].passed = bool(np.all(dv <= 0))
            out["vov_dec"].observed = "yes" if out["vov_dec"].passed else "no"
        rv = _rate(c.nps[h], c.vov[h])
        if rv is not None:
            out["vov_rate"].observed = f"N^{rv:.2f}"
            out["vov_rate"].passed = bool(-1.3 <= rv <= -0.7)
        out["vov_rate"].how = "log-log slope in the last half within −1 ± 0.3"
    else:
        for k in ("vov", "vov_dec", "vov_rate"):
            out[k].observed, out[k].how = "—", "needs the OUTP file"
    # 8-9: FOM
    f = c.fom[h]
    if f.size >= 2 and np.all(f > 0):
        dev = float(np.max(np.abs(f / f.mean() - 1)))
        out["fom"].observed = f"±{100 * dev:.0f} %"
        out["fom"].passed = dev <= FOM_BAND
    out["fom"].how = f"every last-half value within ±{100 * FOM_BAND:.0f} % of their mean"
    tf = _trend(f)
    out["fom_trend"].observed = {None: "too few points", True: "trend",
                                 False: "random"}[tf]
    out["fom_trend"].passed = None if tf is None else not tf
    out["fom_trend"].how = "no rise or fall all through the last half"
    # 10: slope
    if c.slope is not None and np.isfinite(c.slope).any():
        s = c.slope[-1]
        out["slope"].observed = f"{s:.2f}"
        out["slope"].passed = bool(s > SLOPE_LIMIT)
        out["slope"].how = "at the last point (0: too few large scores to fit)"
    else:
        out["slope"].observed, out["slope"].how = "—", "needs the OUTP file"
    return [out[k] for k, _, _ in CHECKS]


def verdict(cs: List[Check]) -> str:
    """One line: how many passed, failed, couldn't be told."""
    p = sum(1 for c in cs if c.passed is True)
    f = sum(1 for c in cs if c.passed is False)
    u = sum(1 for c in cs if c.passed is None)
    s = f"{p} of 10 checks passed"
    if f:
        s += f", {f} missed"
    if u:
        s += f", {u} can't be told"
    return s
