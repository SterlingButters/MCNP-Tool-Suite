"""
Colours for the 3-D views.

* Magnitude (tally values) uses a named colour scale (``CMAPS``; the default is Rainbow,
  blue = low, red = high).  "Blues" is the reference palette's sequential ramp.
* Identity (materials, cells, particle types) uses the 8-hue categorical palette in fixed
  order; tetforge uses the same palette and order.
* Cells left out of the colour scale (relative error above the threshold, or no score) are
  drawn in a neutral grey (see-through in the cell view), which no colour scale uses.

Values are turned into one byte per cell: 0-253 index the ramp, MASK (254) is the grey.
The browser turns bytes into colours with the 256-entry table ``Colormap.lut``, so an
animation only has to ship one byte per face per frame.
"""
from __future__ import annotations

import math
from typing import List, Optional, Sequence, Tuple

import numpy as np

# reference palette (light mode)
PALETTE = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
OTHER = "#9a9890"
SEQ_BLUE = ["#cde2fb", "#b7d3f6", "#9ec5f4", "#86b6ef", "#6da7ec", "#5598e7", "#3987e5",
            "#2a78d6", "#256abf", "#1c5cab", "#184f95", "#104281", "#0d366b"]
# colour scales, low -> high (sampled from the published maps; interpolated in between)
CMAPS = {
    "Rainbow": ["#30123b", "#4145ab", "#4675ed", "#39a2fc", "#1bcfd4", "#24eca6", "#61fc6c",
                "#a4fc3b", "#d1e834", "#f3c63a", "#fe9b2d", "#f36315", "#d93806", "#b11901",
                "#7a0403"],                                     # Turbo (Google, 2019)
    "Viridis": ["#440154", "#482878", "#3e4989", "#31688e", "#26828e", "#1f9e89", "#35b779",
                "#6ece58", "#b5de2b", "#fde725"],
    "Inferno": ["#000004", "#1b0c41", "#4a0c6b", "#781c6d", "#a52c60", "#cf4446", "#ed6925",
                "#fb9b06", "#f7d13d", "#fcffa4"],
    "Cool to warm": ["#3b4cc0", "#688aef", "#99baff", "#c9d8ef", "#edd1c2", "#f7a789",
                     "#e26952", "#b40426"],                       # Moreland
    "Blues": SEQ_BLUE,
}
DEFAULT_CMAP = "Rainbow"
MASKED = "#a09f98"        # neutral grey: "not on the scale"
GREY_OPACITY = 0.35       # grey (masked) cells in the cell view: see-through
GEOMETRY = "#8a94a6"      # reference geometry drawn over data: recessive blue-grey
OUTLINE = "#33415c"       # cut outlines and edges (tetforge's edge colour)
N_RAMP = 254
MASK = 254


def hex_rgb(c: str) -> Tuple[int, int, int]:
    """'#rrggbb' as (r, g, b), 0–255."""
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def rgb01(c: str) -> List[float]:
    """'#rrggbb' as [r, g, b], 0–1."""
    return [v / 255.0 for v in hex_rgb(c)]


def categorical(i: int) -> str:
    """Colour of slot i.  Past the eighth slot everything is OTHER (folded, not cycled)."""
    return PALETTE[i] if 0 <= i < len(PALETTE) else OTHER


def _ramp(stops: Sequence[str], n: int) -> np.ndarray:
    """n colours (uint8 RGB) interpolated in linear-light RGB through ``stops``."""
    s = np.array([hex_rgb(c) for c in stops], float) / 255.0
    lin = np.where(s <= 0.04045, s / 12.92, ((s + 0.055) / 1.055) ** 2.4)
    x = np.linspace(0, 1, len(stops))
    t = np.linspace(0, 1, n)
    out = np.stack([np.interp(t, x, lin[:, k]) for k in range(3)], 1)
    srgb = np.where(out <= 0.0031308, 12.92 * out, 1.055 * out ** (1 / 2.4) - 0.055)
    return np.round(255 * np.clip(srgb, 0, 1)).astype(np.uint8)


class Colormap:
    """A value -> byte -> colour mapping with a fixed range (so frames share one scale)."""

    def __init__(self, vmin: float, vmax: float, log: bool = True,
                 stops: Optional[Sequence[str]] = None, name: Optional[str] = None):
        if log and (not vmin > 0 or not vmax > 0):
            raise ValueError("a log colour scale needs vmin, vmax > 0")
        if not vmax > vmin:
            vmax = vmin * 10 if log else vmin + 1.0
        self.vmin, self.vmax, self.log = float(vmin), float(vmax), bool(log)
        self.name = name if name in CMAPS else DEFAULT_CMAP
        self.stops = list(stops or CMAPS[self.name])
        ramp = _ramp(self.stops, N_RAMP)
        grey = np.array(hex_rgb(MASKED), np.uint8)
        self.table = np.vstack([ramp, grey, grey])          # (256, 3)

    @property
    def lut(self) -> List[int]:
        return self.table.reshape(-1).tolist()

    def index(self, values: np.ndarray, masked: Optional[np.ndarray] = None) -> np.ndarray:
        """Bytes for ``values`` (any shape).  Out-of-range values clamp to the ends; NaN,
        values <= 0 on a log scale, and ``masked`` entries get MASK."""
        v = np.asarray(values, float)
        bad = ~np.isfinite(v)
        if self.log:
            bad |= v <= 0
            with np.errstate(divide="ignore", invalid="ignore"):
                t = (np.log10(np.where(bad, self.vmin, v)) - math.log10(self.vmin)) / \
                    (math.log10(self.vmax) - math.log10(self.vmin))
        else:
            t = (np.where(bad, self.vmin, v) - self.vmin) / (self.vmax - self.vmin)
        idx = np.clip(np.floor(t * N_RAMP), 0, N_RAMP - 1).astype(np.uint8)
        if masked is not None:
            bad |= np.asarray(masked, bool)
        idx[bad] = MASK
        return idx

    def fog_lut(self, density: float = 1.0) -> List[int]:
        """RGBA table (256 x 4) for volume rendering: low values are thin fog, high values
        dense.  ``density`` scales the optical depth (alpha' = 1 - (1 - alpha)^density, the
        same as making the fog that much thicker).  MASK and 255 are fully transparent."""
        t = np.linspace(0, 1, N_RAMP)
        a0 = np.clip(0.03 + 0.72 * t ** 1.3, 0, 0.999)
        rho = max(float(density or 0), 0.0)
        a = 1.0 - (1.0 - a0) ** rho
        out = np.zeros((256, 4), np.uint8)
        out[:N_RAMP, :3] = self.table[:N_RAMP]
        out[:N_RAMP, 3] = np.round(255 * a).astype(np.uint8)
        return out.reshape(-1).tolist()

    def rgb(self, idx: np.ndarray) -> np.ndarray:
        return self.table[np.asarray(idx, np.int64)]

    def ticks(self, max_ticks: int = 7) -> List[Tuple[float, str]]:
        """(position 0..1 along the bar, label) pairs."""
        if self.log:
            lo, hi = math.log10(self.vmin), math.log10(self.vmax)
            d0, d1 = math.ceil(lo - 1e-9), math.floor(hi + 1e-9)
            step = max(1, math.ceil((d1 - d0 + 1) / max_ticks))
            out = [((d - lo) / (hi - lo), _pow10(d)) for d in range(d0, d1 + 1, step)]
            if len(out) < 3:                         # about a decade: 1-2-5 steps
                vals = [m * 10.0 ** d for d in range(d0 - 1, d1 + 1) for m in (1, 2, 5)
                        if self.vmin * (1 - 1e-9) <= m * 10.0 ** d <= self.vmax * (1 + 1e-9)]
                if len(vals) < 3:                    # less than that: linear-looking ticks
                    vals = nice_ticks(self.vmin, self.vmax, max_ticks)
                if len(vals) >= 2:
                    out = [((math.log10(v) - lo) / (hi - lo), _num(v)) for v in vals if v > 0]
                else:
                    out = [(0.0, _num(self.vmin)), (1.0, _num(self.vmax))]
            return out
        vals = nice_ticks(self.vmin, self.vmax, max_ticks)
        return [((v - self.vmin) / (self.vmax - self.vmin), _num(v)) for v in vals]

    def css_gradient(self, n: int = 24) -> str:
        """CSS linear-gradient (bottom = low) for the HTML colour bar."""
        idx = np.linspace(0, N_RAMP - 1, n).round().astype(int)
        cols = [f"rgb({r},{g},{b}) {100 * k / (n - 1):.1f}%"
                for k, (r, g, b) in enumerate(self.table[idx])]
        return "linear-gradient(to top, " + ", ".join(cols) + ")"


_SUP = str.maketrans("-0123456789", "⁻⁰¹²³⁴⁵⁶⁷⁸⁹")


def _pow10(d: int) -> str:
    if d == 0:
        return "1"
    if d == 1:
        return "10"
    return "10" + str(d).translate(_SUP)


def _num(v: float) -> str:
    if v == 0:
        return "0"
    a = abs(v)
    if 1e-3 <= a < 1e5:
        return f"{v:.3g}"
    m, e = f"{v:.2e}".split("e")
    return f"{float(m):g}×10" + str(int(e)).translate(_SUP)


def nice_ticks(lo: float, hi: float, n: int = 6) -> List[float]:
    """About ``n`` round tick values from ``lo`` to ``hi``."""
    span = hi - lo
    if span <= 0:
        return [lo]
    raw = span / max(n - 1, 1)
    mag = 10 ** math.floor(math.log10(raw))
    step = min((s * mag for s in (1, 2, 2.5, 5, 10) if s * mag >= raw), default=10 * mag)
    first = math.ceil(lo / step - 1e-9) * step
    out, v = [], first
    while v <= hi + 1e-9 * step:
        out.append(round(v, 12))
        v += step
    return out


def auto_range(values: np.ndarray, masked: Optional[np.ndarray] = None, log: bool = True,
               max_decades: float = 10.0) -> Tuple[float, float]:
    """Colour range covering the unmasked values (all frames at once).  A log range is
    capped at ``max_decades`` below the maximum, so a few near-zero scores do not wash the
    scale out."""
    v = np.asarray(values, float).reshape(-1)
    ok = np.isfinite(v)
    if masked is not None:
        ok &= ~np.asarray(masked, bool).reshape(-1)
    if log:
        ok &= v > 0
    if not ok.any():
        return (1e-12, 1.0) if log else (0.0, 1.0)
    lo, hi = float(v[ok].min()), float(v[ok].max())
    if log:
        lo = max(lo, hi * 10 ** -max_decades)
        if hi <= lo:
            lo, hi = hi / 10, hi * 10 if hi > 0 else 1.0
    elif hi <= lo:
        lo, hi = lo - 0.5 * (abs(lo) or 1), hi + 0.5 * (abs(hi) or 1)
    return lo, hi
