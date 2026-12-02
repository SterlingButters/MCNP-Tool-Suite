"""The PRINT card (MCNP 6.3.2 manual §5.13.3, Table 5.27): which print tables the run
writes to its output file, read from and written to the deck.

    TABLES                         (number, type, description) of every table
    printed(tokens)                the set of controllable tables a PRINT card produces
    card(wanted)                   the shortest PRINT entries giving exactly that set
                                   (None: no PRINT card; []: a blank PRINT card)

Types: "basic" tables are always printed and can't be controlled; "default" tables are
printed unless turned off; "optional" tables only when asked for; table 175 ("shorten")
is printed short unless the full output is asked for. Two links the code enforces:
tables 161 and 162 follow table 160, and table 87 needs 85 and 87 named on the card.
"""
from __future__ import annotations

from typing import List, Optional, Sequence, Set

TABLES = [
    (10, "optional", "Source coefficients and distribution"),
    (20, "optional", "Weight-window information"),
    (30, "optional", "Tally description"),
    (32, "optional", "Mesh tally description"),
    (35, "optional", "Coincident detectors"),
    (38, "optional", "Fission multiplicity data (with table 30)"),
    (40, "optional", "Material composition"),
    (41, "default", "LAHET physics options"),
    (44, "optional", "Activities of the materials (SDEF PAR = SP)"),
    (50, "optional", "Cell volumes and masses, surface areas"),
    (60, "basic", "Cell importance"),
    (62, "basic", "Forced collision and exponential transform"),
    (70, "optional", "Surface coefficients"),
    (72, "basic", "Cell temperatures"),
    (80, "optional", "ESPLT / TSPLT importance ratios"),
    (85, "optional", "Charged-particle stopping powers and straggling (multigroup: adjoint "
                     "biasing fluxes)"),
    (86, "optional", "Electron bremsstrahlung and secondary production"),
    (87, "optional", "Secondary heavy-ion stopping powers and straggling (needs 85)"),
    (90, "optional", "KCODE source data"),
    (95, "default", "GENXS tally input"),
    (98, "optional", "Physical constants and compile options"),
    (100, "basic", "Cross-section tables"),
    (101, "basic", "Particle and energy limits"),
    (102, "optional", "Assignment of S(α,β) data to nuclides"),
    (110, "optional", "Initial phase-space values for the first 50 histories"),
    (115, "default", "Fission multiplicity summary"),
    (117, "default", "Spontaneous and induced fission multiplicities and moments"),
    (118, "default", "Neutron captures, moments and multiplicity distributions"),
    (120, "optional", "Analysis of the quality of the importance function"),
    (126, "basic", "Particle activity in each cell"),
    (128, "optional", "Universe map (only if asked for in the first run)"),
    (130, "optional", "Neutron / photon / electron weight balance"),
    (140, "optional", "Neutron / photon nuclide activity"),
    (150, "optional", "DXTRAN diagnostics"),
    (160, "default", "TFC bin tally analysis"),
    (161, "default", "Empirical history-score PDF plot (follows 160)"),
    (162, "default", "Empirical history-score CDF plots (follows 160)"),
    (163, "optional", "ROC curve data"),
    (170, "optional", "Source distribution frequency tables, surface source"),
    (175, "shorten", "Estimated keff results by cycle (checked: every cycle; else short)"),
    (178, "optional", "Estimated keff results by batch size"),
    (179, "optional", "ASCII plot of keff one-sigma interval versus cycle"),
    (190, "basic", "Weight-window generator summary"),
    (198, "optional", "Weight windows from multigroup fluxes"),
    (199, "optional", "Weight-window diagnostics"),
    (200, "basic", "Weight-window-generated values"),
    (210, "default", "Burnup summary"),
    (220, "default", "Burnup summary summed over all materials"),
]
BASIC = {n for n, t, _ in TABLES if t == "basic"}
DEFAULT = {n for n, t, _ in TABLES if t == "default"}
OPTIONAL = {n for n, t, _ in TABLES if t == "optional"}
CONTROLLABLE = (DEFAULT | OPTIONAL | {175})
EVERYTHING = (CONTROLLABLE - {87})       # what a blank PRINT card prints (175 in full)


def _ints(tokens: Sequence[str]) -> List[int]:
    out = []
    for t in tokens:
        try:
            out.append(int(float(t)))
        except ValueError:
            pass
    return out


def printed(tokens: Optional[Sequence[str]]) -> Set[int]:
    """Controllable tables a PRINT card prints (175 in the set = its full version).
    ``tokens`` None: no PRINT card."""
    if tokens is None:
        return set(DEFAULT)
    vals = _ints(tokens)
    if not vals:
        return set(EVERYTHING)
    if any(v < 0 for v in vals):
        off = {-v for v in vals if v < 0}
        on = {v for v in vals if v > 0}
        out = set(EVERYTHING) - off
        if 160 in off:
            out -= {161, 162}
        if 87 in on and 85 in out:
            out.add(87)
        return out
    on = set(vals) & CONTROLLABLE
    out = {v for v in on if v != 175}
    if 160 in out:
        out |= {161, 162}
    else:
        out -= {161, 162}
    if 87 in out and 85 not in out:
        out.discard(87)
    return out


def normalise(wanted: Set[int]) -> Set[int]:
    """The set the code can actually give: 161 / 162 with 160, 87 only with 85."""
    w = set(wanted) & CONTROLLABLE
    if 160 in w:
        w |= {161, 162}
    else:
        w -= {161, 162}
    if 87 in w:
        w.add(85)
    return w


def card(wanted: Set[int]) -> Optional[List[str]]:
    """Shortest PRINT entries giving ``wanted`` (normalised first): None for no card,
    [] for a blank PRINT card."""
    w = normalise(wanted)
    if w == DEFAULT:
        return None
    if w == EVERYTHING:
        return []
    cands = []
    if 175 not in w:                                        # positive: short 175 anyway
        pos = sorted(v for v in w if v not in (161, 162))
        if pos:
            cands.append([str(v) for v in pos])
    neg = sorted(v for v in EVERYTHING - w if v not in (161, 162))
    toks = [str(-v) for v in neg] or ["-1"]           # (-1: "everything, except")
    if 87 in w:
        toks += ["85", "87"]
    cands.append(toks)
    best = min(cands, key=len)
    assert printed(best) == w, (best, w)
    return best


def describe(tokens: Optional[Sequence[str]]) -> str:
    """What a PRINT card (its entries; None: no card) prints, in a line."""
    if tokens is None:
        return "No PRINT card: the basic and default tables (175 short)."
    if not tokens:
        return "PRINT (blank): every table that applies, 175 in full (87 only if named)."
    return "PRINT " + " ".join(tokens)
