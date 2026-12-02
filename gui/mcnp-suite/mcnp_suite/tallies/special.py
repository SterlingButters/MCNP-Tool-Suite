"""Special treatments (FT, manual §5.9.18) as named configurations (Modifiers › Special).

A configuration is the FT keywords a tally gets, with their parameters, and the user bins
(FU) the ones that bin by something need. Collision bins are one of them: INC with ranges of
collision counts (``0, 1, 2-4, 5+``, ``collisions.py``), written as FU bounds — so the old
Collisions library is folded in here, and one configuration owns a tally's FT and FU cards.

    {"name", "keywords": [{"k": "GEB", "params": "0 0.05 0"}, …],
     "ranges": [[0, 0], [1, None]]     INC's collision ranges (with INC)
     "fu": "1 2 3"                     user bins for ICD, SCD, PTT, TAG, RES … (not INC)}

    validate(item)                      what MCNP refuses (counts, one user-bin keyword …)
    ft_tokens(item) / fu_tokens(item)   the cards' entries
    for_fmesh(item) -> [INC lo hi] | error    an FMESH takes collision counts only (INC)
    check_on(tally, item) -> (error, [notes])  against one tally (type, an FU of its own)
    write(text, plain, mesh, item | None) -> text
    builtins()                          the collision presets (Uncollided / collided …)
    card_preview(item)
The deck keeps the name as ``$ ft=name`` on the FT card (FMESH: in its comment).
"""
from __future__ import annotations

import re
from typing import List, Optional, Sequence, Tuple

from . import collisions

# keyword: (manual §, what it does, parameter count: int, (lo, hi) or None = not checked)
KEYWORDS = {
    "FRV": ("5.9.18.1", "reference direction (x y z) for F1 / F2 cosine bins", 3),
    "GEB": ("5.9.18.2", "Gaussian energy broadening: FWHM = a + b·√(E + c·E²)", 3),
    "TMC": ("5.9.18.3", "time convolution: a square source pulse from a to b (shakes)", 2),
    "INC": ("5.9.18.4", "bins by number of collisions: ranges of counts (0, 1, 2-4, 5+)", 0),
    "ICD": ("5.9.18.5", "bins by the cell each detector score came from (FU: cells)", 0),
    "SCX": ("5.9.18.6", "bins by the sampled bin of source distribution k", 1),
    "SCD": ("5.9.18.7", "bins by which source distribution was used (FU: distributions)", 0),
    "ELC": ("5.9.18.8", "electron current: c = 1 negative scores for negative charge, "
            "2 particles / antiparticles apart, 3 both", 1),
    "PTT": ("5.9.18.9", "bins multigroup particle types by mass (FU: masses, MeV)", 0),
    "PHL": ("5.9.18.10", "pulse-height light tally with anticoincidence (F8)", None),
    "CAP": ("5.9.18.11", "coincidence capture (F8): [-mc] [-mo] i1 i2 [GATE td tw] "
            "[EDEP tg tt]", None),
    "RES": ("5.9.18.12", "bins by heavy ion / residual nucleus: [z1 z2] or ZAs", None),
    "TAG": ("5.9.18.13", "tally tagging by where a particle was made: a = 1, 2 or 3 "
            "(FU: tags)", 1),
    "LET": ("5.9.18.14", "energies as linear energy transfer (stopping power)", 0),
    "ROC": ("5.9.18.15", "receiver-operator characteristic curves: nhb [m]", (1, 2)),
    "PDS": ("5.9.18.16", "point-detector sampling: c", 1),
    "FFT": ("5.9.18.17", "first fission tally: [LKJI]", (0, 1)),
    "COM": ("5.9.18.18", "Compton image tally: t a", 2),
    "SPM": ("5.9.18.19", "scatter probability matrix: na (no other FT keyword)", 1),
    "MGC": ("5.9.18.20", "flux-weighted multigroup cross sections: fg", 1),
    "FNS": ("5.9.18.21", "induced fission neutron spectra: nt (no other FT keyword)", 1),
    "LCS": ("5.9.18.22", "Legendre coefficients of scatter: lo (no other FT keyword)", 1),
}
ORDER = list(KEYWORDS)
USER_BINS = {"INC", "ICD", "SCD", "SCX", "PTT", "PHL", "RES", "TAG", "FFT"}  # one a tally
NEEDS_FU = {"ICD", "SCD", "PTT"}            # (INC's FU comes from its ranges)
ALONE = {"SPM", "FNS", "LCS"}
ONLY_ON = {"FRV": (1, 2), "ELC": (1,), "PHL": (8,), "CAP": (8,), "ROC": (8,)}


def keywords(item: dict) -> List[Tuple[str, List[str]]]:
    """[(keyword, parameters)] in MCNP's order of the list above."""
    out = {}
    for x in item.get("keywords") or []:
        k = str(x.get("k") or "").upper()
        if k:
            out[k] = str(x.get("params") or "").split()
    return [(k, out[k]) for k in ORDER if k in out] + \
        [(k, v) for k, v in out.items() if k not in KEYWORDS]


def validate(item: dict) -> None:
    """ValueError for what MCNP refuses (or the configuration can't write)."""
    ks = keywords(item)
    if not ks:
        raise ValueError("tick at least one treatment")
    for k, params in ks:
        if k not in KEYWORDS:
            raise ValueError(f"{k} is not an FT keyword")
        spec = KEYWORDS[k][2]
        if isinstance(spec, int) and len(params) != spec:
            raise ValueError(f"{k} takes {spec} parameter{'s' if spec != 1 else ''}, not "
                             f"{len(params)}")
        if isinstance(spec, tuple) and not spec[0] <= len(params) <= spec[1]:
            raise ValueError(f"{k} takes {spec[0]} to {spec[1]} parameters")
        if k in ("ELC", "TAG") and params and params[0] not in ("1", "2", "3"):
            raise ValueError(f"{k}: 1, 2 or 3")
        if k == "GEB":
            try:
                [float(p) for p in params]
            except ValueError:
                raise ValueError("GEB a b c: numbers (MeV, MeV^½, 1/MeV)") from None
    words = [k for k, _ in ks]
    users = [k for k in words if k in USER_BINS]
    if len(users) > 1:
        raise ValueError(" and ".join(users) + " both use the tally's user bins (FU): one "
                         "of them per tally")
    alone = [k for k in words if k in ALONE]
    if alone and len(words) > 1:
        raise ValueError(f"{alone[0]} takes no other FT keyword")
    if "INC" in words:
        collisions.validate(item.get("ranges") or [])
    for k in words:
        if k in NEEDS_FU and not str(item.get("fu") or "").split():
            raise ValueError(f"{k} needs its user bins (FU entries)")


def ft_tokens(item: dict) -> List[str]:
    out = []
    for k, params in keywords(item):
        out += [k] + params
    return out


def fu_tokens(item: dict) -> Optional[List[str]]:
    """The FU entries: INC's collision bounds, or the user bins typed; None: no FU."""
    words = [k for k, _ in keywords(item)]
    if "INC" in words:
        return [str(x) for x in collisions.fu_bounds(item.get("ranges") or [])]
    fu = str(item.get("fu") or "").split()
    if fu and any(k in USER_BINS for k in words):
        return fu
    return None


def for_fmesh(item: dict) -> List[str]:
    """An FMESH's INC keyword values; ValueError when the configuration isn't that."""
    words = [k for k, _ in keywords(item)]
    if words != ["INC"]:
        raise ValueError("an FMESH takes collision counts only (INC low high)")
    return collisions.fmesh_inc(item.get("ranges") or [])


def check_on(tally: dict, item: dict) -> Tuple[Optional[str], List[str]]:
    """(error, notes) for this configuration on one tally."""
    try:
        validate(item)
    except ValueError as err:
        return str(err), []
    if tally.get("mesh"):
        try:
            for_fmesh(item)
        except ValueError as err:
            return str(err), []
        return None, []
    ft = (tally.get("slots") or {}).get("FT") or {}
    words = [k for k, _ in keywords(item)]
    if ft.get("fu") and not ft.get("name") and not ft.get("user_bins") and \
            any(k in USER_BINS for k in words):
        return ("its FU card holds user bins for TALLYX; this configuration's "
                f"{next(k for k in words if k in USER_BINS)} would take them over"), []
    notes = []
    t = int(tally.get("type") or 0)
    for k in words:
        if k in ONLY_ON and t not in ONLY_ON[k]:
            notes.append(f"{k} is for F{' / F'.join(str(x) for x in ONLY_ON[k])} tallies")
    return None, notes


def text(item: dict) -> str:
    """'GEB 0 0.05 0 · INC 0, 1+' (what a configuration holds, short)."""
    parts = []
    for k, params in keywords(item):
        if k == "INC":
            parts.append("INC " + collisions.text(item.get("ranges") or []))
        else:
            parts.append(" ".join([k] + params))
    if item.get("fu") and "INC" not in [k for k, _ in keywords(item)]:
        parts.append("FU " + " ".join(str(item["fu"]).split()))
    return " · ".join(parts)


def card_preview(item: dict) -> str:
    lines = ["FTn " + " ".join(ft_tokens(item))]
    fu = fu_tokens(item)
    if fu:
        lines.append("FUn " + " ".join(fu))
    try:
        lines.append("FMESHn … INC " + " ".join(for_fmesh(item)))
    except ValueError:
        lines.append("(not for an FMESH: it takes collision counts only)")
    return "\n".join(lines)


def builtins() -> List[dict]:
    """The collision presets, as configurations (INC with their ranges)."""
    return [{"name": c["name"], "keywords": [{"k": "INC", "params": ""}],
             "ranges": c["ranges"], "source": "built-in"} for c in collisions.builtins()]


def from_collision(c: dict) -> dict:
    """An item of the old Collisions library as a configuration."""
    return {"name": c["name"], "keywords": [{"k": "INC", "params": ""}],
            "ranges": c["ranges"], "source": c.get("source", "GUI")}


# ============================================================================ the deck
def _had_user_bins(tokens: Sequence[str]) -> bool:
    return any(t.upper() in USER_BINS for t in tokens or [])


def write(text: str, plain: Sequence[int], mesh: Sequence[int], item: Optional[dict]) -> str:
    """The configuration (None: none) on F tallies ``plain`` (FT, and FU when its
    treatments bin by something; an FU of the old FT's user bins goes) and FMESH tallies
    ``mesh`` (INC low high)."""
    from .. import deck
    name = (item or {}).get("name")
    for n in plain:
        b = deck.syntax.blocks(text)
        cards = deck.syntax.cards(b.lines, *b.data)
        old = next((c for c in cards if c.name == "FT" and c.number == n), None)
        text = deck.set_tally_card(text, [n], "FT", ft_tokens(item) if item else None,
                                   comment=f"ft={name}" if item else "")
        fu = fu_tokens(item) if item else None
        if fu is not None:
            text = deck.set_tally_card(text, [n], "FU", fu, comment=f"ft={name}")
        elif old is not None and _had_user_bins(old.tokens):
            text = deck.set_tally_card(text, [n], "FU", None)
    for n in mesh:
        vals = for_fmesh(item) if item else None
        text = deck.set_fmesh_keyword(text, n, "INC", vals, tag=("inc", name if item else None))
    return text


def slot(ft, fu, tag) -> dict:
    """A tally's FT slot from its FT / FU cards (``tag``: the model's tag reader)."""
    toks = list(ft.tokens) if ft else []
    name = (tag(ft, "ft") if ft else None) or (tag(fu, "inc") if fu and any(
        t.upper() == "INC" for t in toks) else None) or (tag(fu, "ft") if fu else None)
    words = [t.upper() for t in toks if re.fullmatch(r"[A-Za-z]+", t)]
    out = {"tokens": toks, "fu": fu is not None, "name": name,
           "user_bins": any(w in USER_BINS for w in words)}
    if toks:
        r = collisions.from_fu(fu.tokens) if fu and "INC" in words else []
        out["text"] = " ".join(toks) + (f" ({collisions.text(r)})" if r else "")
    return out
