"""Mesh-based weight windows from FMESH results (MAGIC), written as an MCNP wwinp file.

    tallies_in(path)                 {id: MeshTally} from a MESHTAL file or a runtape
    generate(tallies, settings, …)   -> (WWMesh, Report)
    write(mesh, path)                the wwinp file (MCNP 6.3 manual, Appendix A)
    link(text, particles)            the deck's WWP:p cards read that file (SWITCHN = −1)

The method is MAGIC (Davis & Turner, "Method of Automatic Generation of Importances by
Calculation", UKAEA): a forward flux map is turned into weight-window lower bounds
proportional to the flux, so particles split as they go where the flux falls and are
rouletted where it rises. Per particle and per energy / time group g, voxel v:

    w(v, g) = 0.5 · scale · (φ(v, g) / φ_ref(g)) ^ p

with p the de-tuning power (1 = straight MAGIC; < 1 flattens the windows, which tames
splitting where the map is noisy), and φ_ref the flux at the source (default) or the
group's maximum, so the window around the reference voxel is [0.5, 0.5 · WUPN] and holds a
weight-1 source particle. Like the open-source mesh2ww (repositony/mesh2ww), voxels whose
relative error is above a limit, or that never scored, get no window (0: analogue). On top
of that:

* holes: leave analogue, fill from the neighbouring windows (log-space average, spread
  outward until every voxel has one), or keep the windows of a previous wwinp file there
  — the MAGIC iteration: each run extends the map where the last one was too thin
* neighbour ratio: optionally raise any lower bound more than R times below a neighbour's,
  so a particle crossing one voxel boundary never splits into more than about R
* normalised at the source position (from the deck's SDEF POS) rather than the maximum,
  which is not where the source is when the mesh resolves a streaming path or a hot spot
* several particles (one FMESH each, same mesh) in one file; every energy and time group
  or the total only; cylindrical meshes as well as rectangular
* a report per particle and group: coverage, dynamic range, largest neighbour ratio, the
  window at the source, and warnings
* the file opens in the plotter's Weight windows view, and the deck is linked to it from
  the Variance Reduction tab
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

TOP = 1.0e36                       # upper bound written for the last energy / time group
PARTICLE_SYMBOLS = {1: "n", 2: "p", 3: "e", 4: "|", 8: "f", 9: "h", 20: "/", 31: "d",
                    32: "t", 33: "s", 34: "a", 35: "*"}


@dataclass
class Settings:
    power: float = 0.7             # de-tuning p: w ∝ φ^p
    max_error: float = 0.5         # voxels with a larger rel. error get no window
    groups: str = "total"          # "total" | "all" (every energy and time group)
    normalize: str = "source"      # "source" | "max"
    source: Optional[Sequence[float]] = None   # the source point (cm), for "source"
    holes: str = "analogue"        # "analogue" | "fill" | "previous"
    previous: Optional[str] = None # wwinp / wwout of the last iteration, for "previous"
    max_ratio: Optional[float] = None          # neighbour ratio cap (None: off)
    scale: float = 1.0


@dataclass
class GroupStats:
    particle: str
    group: str
    voxels: int
    windows: int
    filled: int
    lo: float
    hi: float
    max_neighbour_ratio: float
    at_source: Optional[float]


@dataclass
class Report:
    stats: List[GroupStats] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def rows(self) -> List[dict]:
        out = []
        for s in self.stats:
            out.append({
                "particle": s.particle, "group": s.group,
                "coverage": f"{100 * s.windows / max(s.voxels, 1):.1f} %",
                "filled": s.filled,
                "range": (f"{s.lo:.3g} – {s.hi:.3g}" if s.windows else "—"),
                "decades": (f"{np.log10(s.hi / s.lo):.1f}" if s.windows and s.lo > 0 else "—"),
                "ratio": (f"{s.max_neighbour_ratio:.3g}" if s.max_neighbour_ratio > 0 else "—"),
                "source": (f"{s.at_source:.3g}" if s.at_source else "—"),
            })
        return out


# =============================================================================== input
def tallies_in(path: str):
    """{id: MeshTally} of a MESHTAL text file or a runtape .h5 (out=xdmf meshes)."""
    from mcnpviz import h5io, meshtal
    if meshtal.is_meshtal(path):
        return meshtal.read(path)
    return h5io.read_fmesh(path)


def describe(mt) -> dict:
    """One row of the FMESH picker."""
    from mcnpviz.h5io import PARTICLE_NAMES
    ne = mt.n_energy - (1 if mt.energy_total else 0)
    nt = mt.n_time - (1 if mt.time_total else 0)
    return {"id": mt.id, "tally": f"FMESH{mt.id}",
            "particle": PARTICLE_NAMES.get(mt.particle, "?").lower().replace("_", " "),
            "mesh": f"{mt.geometry} {'×'.join(str(n) for n in mt.shape)}",
            "groups": f"{ne} E" + (f" × {nt} t" if nt > 1 else ""),
            "scored": f"{100 * np.mean(mt.mean[-1, -1] > 0):.0f} %"}


def source_point(text: str) -> Optional[Tuple[float, float, float]]:
    """SDEF POS = x y z of the deck, when it is a fixed point (not a distribution)."""
    from ..deck import cardio
    toks = cardio.get(text or "", "SDEF")
    if not toks:
        return None
    m = re.search(r"\bPOS\s*=?\s*(\S+)(?:\s+(\S+))?(?:\s+(\S+))?", " ".join(toks), re.I)
    if not m:
        return (0.0, 0.0, 0.0)                   # SDEF's default position
    try:
        return tuple(float(v) for v in m.groups())
    except (TypeError, ValueError):
        return None                              # POS = Dn, or a dependent distribution


def rotated_meshes(text: str) -> Dict[int, str]:
    """{tally id: TR} for FMESH cards with a transformation (MESHTAL coordinates are then
    in the mesh's own frame, not the problem's)."""
    from ..deck import cardio
    out = {}
    for head in cardio.data_cards(text or ""):
        m = re.match(r"FMESH(\d+)", head, re.I)
        if m:
            tr = re.search(r"\bTR\s*=?\s*(\d+)", " ".join(cardio.get(text, head) or []), re.I)
            if tr:
                out[int(m.group(1))] = tr.group(1)
    return out


# =============================================================================== core
def generate(tallies: Sequence, settings: Settings, probid: str = "",
             deck_text: str = "") -> tuple:
    """WWMesh + Report from FMESH tallies (one per particle, same mesh)."""
    from mcnpviz import wwio
    if not tallies:
        raise ValueError("pick at least one FMESH tally")
    s = settings
    if not (0 < s.power <= 2):
        raise ValueError("power must be in (0, 2]")
    if not (0 < s.max_error <= 1):
        raise ValueError("the error limit must be in (0, 1]")
    if s.max_ratio is not None and s.max_ratio <= 1:
        raise ValueError("the neighbour ratio cap must be above 1")
    rep = Report()
    ref = tallies[0]
    seen = {}
    for mt in tallies:
        if mt.particle <= 0:
            raise ValueError(f"FMESH{mt.id}: its particle is not named in the file")
        if mt.particle in seen:
            raise ValueError(f"FMESH{mt.id} and FMESH{seen[mt.particle]} are both "
                             f"{particle_symbol(mt.particle)}: one mesh per particle")
        seen[mt.particle] = mt.id
        if not _same_mesh(ref, mt):
            raise ValueError(f"FMESH{mt.id} is not on the same mesh as FMESH{ref.id}: one "
                             "weight-window file holds one mesh")
        tr = getattr(mt, "transform", None)
        if tr is not None and not np.allclose(tr[0], np.eye(3)):
            raise ValueError(f"FMESH{mt.id} is rotated (TR): a wwinp mesh can't be")
    rot = rotated_meshes(deck_text)
    for mt in tallies:
        if mt.id in rot:
            raise ValueError(f"FMESH{mt.id} has TR={rot[mt.id]} in the deck: its MESHTAL "
                             "coordinates are in the mesh's own frame and a wwinp mesh has "
                             "no transformation")
    if ref.geometry not in ("xyz", "cyl"):
        raise ValueError(f"{ref.geometry} meshes are not supported (rectangular, cylindrical)")

    prev = None
    if s.holes == "previous":
        if not s.previous:
            raise ValueError("give the previous weight-window file")
        prev = wwio.read(os.path.expanduser(s.previous))
        if tuple(prev.shape) != tuple(ref.shape) or prev.geometry != ref.geometry:
            raise ValueError(f"{os.path.basename(s.previous)} is on another mesh "
                             f"({prev.geometry} {prev.shape}, here {ref.geometry} {ref.shape})")

    src_idx = None
    if s.normalize == "source":
        if s.source is None:
            rep.notes.append("no fixed source point (SDEF POS): normalised at the maximum")
        else:
            src_idx = _voxel_of(ref, np.asarray(s.source, float))
            if src_idx is None:
                rep.warnings.append(f"the source point {tuple(s.source)} is outside the mesh: "
                                    "normalised at the maximum")

    mesh = wwio.WWMesh(path="", probid=(probid or "mcnp-suite wwgen")[:19],
                       geometry=ref.geometry, edges=tuple(np.asarray(e, float) for e in ref.edges),
                       origin=_origin(ref), axis=_axis(ref), vector=_vector(ref))
    for mt in tallies:
        part, t_lab, e_lab, times, energies = _groups(mt, s.groups)
        nt, ne = part.shape[:2]
        shape = tuple(mt.shape)
        flux, err = part[..., 0], part[..., 1]
        bounds = np.zeros(flux.shape)
        sym = particle_symbol(mt.particle)
        for t in range(nt):
            for e in range(ne):
                w, st = _group_windows(flux[t, e], err[t, e], s, src_idx, mt.geometry)
                filled = 0
                hole = w <= 0
                if s.holes == "fill" and hole.any() and (~hole).any():
                    w, filled = _fill(w, shape, mt.geometry)
                elif prev is not None and hole.any():
                    pw = _previous(prev, mt.particle, t, e, nt, ne)
                    if pw is None:
                        rep.warnings.append(f"{sym}: the previous file has no matching "
                                            f"group {e + 1} / {t + 1}; holes stay analogue")
                    else:
                        take = hole & (pw > 0)
                        w[take] = pw[take]
                        filled = int(take.sum())
                if s.max_ratio:
                    w = _cap_ratio(w, s.max_ratio, shape, mt.geometry)
                bounds[t, e] = w
                group = " · ".join(x for x in (e_lab[e], t_lab[t]) if x)
                rep.stats.append(_stats(sym, group, w, filled, src_idx, shape, mt.geometry))
                rep.notes.extend(f"{sym} {group}: {n}" for n in st)
        mesh.particles[mt.particle] = wwio.WWParticle(
            mt.particle, energies, times if nt > 1 else np.array([]),
            bounds.reshape(nt, ne, -1))
    _warn(rep, s)
    return mesh, rep


def particle_symbol(p):
    """MCNP's symbol of a particle number (1 → 'n')."""
    return PARTICLE_SYMBOLS.get(p, str(p))


def _same_mesh(a, b) -> bool:
    if a.geometry != b.geometry or tuple(a.shape) != tuple(b.shape):
        return False
    if not all(np.allclose(x, y, rtol=1e-6, atol=1e-6) for x, y in zip(a.edges, b.edges)):
        return False
    if a.geometry == "cyl":
        return (np.allclose(a.origin, b.origin) and np.allclose(a.axis, b.axis)
                and np.allclose(a.vector, b.vector))
    return True


def _origin(mt):
    if mt.geometry == "xyz":
        return np.array([e[0] for e in mt.edges], float)
    return np.asarray(mt.origin, float)


def _axis(mt):
    """wwinp: the point (x1, y1, z1) on the axis — at the top of the mesh."""
    if mt.geometry == "xyz":
        return np.array([0.0, 0, 1])
    a = np.asarray(mt.axis, float)
    return a / np.linalg.norm(a) * float(mt.edges[1][-1])


def _vector(mt):
    if mt.geometry == "xyz":
        return np.array([1.0, 0, 0])
    v = np.asarray(mt.vector, float)
    return v / np.linalg.norm(v) * float(mt.edges[0][-1])


def _voxel_of(mt, p):
    """Flat index of the voxel holding the point p (problem coordinates), or None."""
    if mt.geometry == "xyz":
        q = p
    else:
        a = np.asarray(mt.axis, float)
        a = a / np.linalg.norm(a)
        v = np.asarray(mt.vector, float)
        v = v - a * (v @ a)
        v = v / np.linalg.norm(v)
        d = p - np.asarray(mt.origin, float)
        z = d @ a
        rad = d - z * a
        r = np.linalg.norm(rad)
        th = (np.arctan2(np.cross(v, rad) @ a, rad @ v) / (2 * np.pi)) % 1.0
        q = np.array([r, z, th])
    idx = []
    for e, x in zip(mt.edges, q):
        if x < e[0] or x > e[-1]:
            return None
        idx.append(min(int(np.searchsorted(e, x, side="right")) - 1, e.size - 2))
    return int(np.ravel_multi_index(idx, mt.shape))


def _groups(mt, which):
    """(values [t, e, i, j, k, 2] (flux, err), time labels, energy labels, WWT, WWE)."""
    ne_b = mt.n_energy - (1 if mt.energy_total else 0)
    nt_b = mt.n_time - (1 if mt.time_total else 0)
    shape = mt.shape
    if which == "total":
        e_i = [mt.n_energy - 1]
        t_i = [mt.n_time - 1]
        energies, times = np.array([TOP]), np.array([TOP])
        e_lab, t_lab = ["all energies"], [""]
    else:
        e_i, t_i = list(range(ne_b)), list(range(nt_b))
        energies = np.asarray(mt.energy[1:ne_b + 1], float).copy()
        energies[-1] = TOP
        times = np.asarray(mt.time[1:nt_b + 1], float).copy()
        times[-1] = TOP
        e_lab = [x for x in mt.energy_labels()[:ne_b]] if ne_b > 1 else ["all energies"]
        t_lab = [x for x in mt.time_labels()[:nt_b]] if nt_b > 1 else [""]
    vals = np.stack([mt.mean, mt.rel_err], axis=-1)
    part = vals[t_i][:, e_i]
    return part.reshape(len(t_i), len(e_i), int(np.prod(shape)), 2), t_lab, e_lab, times, energies


def _group_windows(phi, err, s: Settings, src_idx, geometry):
    notes = []
    phi = np.asarray(phi, float)
    err = np.asarray(err, float)
    ok = (phi > 0) & np.isfinite(phi) & (err <= s.max_error)
    w = np.zeros_like(phi)
    if not ok.any():
        notes.append("no voxel scored below the error limit: all analogue")
        return w, notes
    ref = None
    if src_idx is not None:
        if ok[src_idx]:
            ref = phi[src_idx]
        else:
            notes.append("the source voxel has no reliable flux: normalised at the maximum")
    if ref is None:
        ref = phi[ok].max()
    w[ok] = 0.5 * s.scale * (phi[ok] / ref) ** s.power
    return w, notes


def _neighbours(shape, geometry):
    """[(axis, wraps)] for neighbour sweeps; the θ axis of a full-turn cylinder wraps."""
    return [(a, geometry == "cyl" and a == 2 and shape[2] > 2) for a in range(3)]


def _fill(w, shape, geometry):
    """Holes get the log-average of their windowed neighbours, spreading outward."""
    L = np.where(w > 0, np.log(np.where(w > 0, w, 1.0)), np.nan).reshape(shape)
    filled = 0
    for _ in range(sum(shape)):
        hole = np.isnan(L)
        if not hole.any():
            break
        tot = np.zeros(shape)
        cnt = np.zeros(shape)
        for ax, wrap in _neighbours(shape, geometry):
            for d in (1, -1):
                nb = _shift(L, d, ax, wrap)
                good = ~np.isnan(nb)
                tot[good] += nb[good]
                cnt[good] += 1
        new = hole & (cnt > 0)
        if not new.any():
            break
        L[new] = tot[new] / cnt[new]
        filled += int(new.sum())
    out = np.where(np.isnan(L), 0.0, np.exp(L)).ravel()
    return out, filled


def _shift(a, d, ax, wrap):
    """a shifted by d along ax: out[i] = a[i - d]; NaN where nothing comes in."""
    if wrap:
        return np.roll(a, d, axis=ax)
    out = np.full_like(a, np.nan)
    src = [slice(None)] * 3
    dst = [slice(None)] * 3
    if d > 0:
        src[ax], dst[ax] = slice(0, -d), slice(d, None)
    else:
        src[ax], dst[ax] = slice(-d, None), slice(0, d)
    out[tuple(dst)] = a[tuple(src)]
    return out


def _cap_ratio(w, R, shape, geometry):
    """Raise lower bounds so none is more than R below a neighbour's (holes stay holes)."""
    L = np.where(w > 0, np.log(np.where(w > 0, w, 1.0)), np.nan).reshape(shape)
    has = ~np.isnan(L)
    lr = np.log(R)
    for _ in range(sum(shape) + 1):
        best = L.copy()
        for ax, wrap in _neighbours(shape, geometry):
            for d in (1, -1):
                nb = _shift(L, d, ax, wrap) - lr
                best = np.fmax(best, np.where(has, nb, np.nan))
        best[~has] = np.nan
        if np.allclose(np.nan_to_num(best), np.nan_to_num(L)):
            break
        L = best
    return np.where(has, np.exp(L), 0.0).ravel()


def _max_ratio(w, shape, geometry):
    a = w.reshape(shape)
    worst = 0.0
    for ax, wrap in _neighbours(shape, geometry):
        b = _shift(a, 1, ax, wrap)
        both = (a > 0) & (np.nan_to_num(b) > 0)
        if both.any():
            r = np.maximum(a[both] / b[both], b[both] / a[both])
            worst = max(worst, float(r.max()))
    return worst


def _previous(prev, particle, t, e, nt, ne):
    p = prev.particles.get(particle)
    if p is None or p.bounds.shape[0] != nt or p.bounds.shape[1] != ne:
        return None
    return np.asarray(p.bounds[t, e], float)


def _stats(sym, group, w, filled, src_idx, shape, geometry):
    on = w > 0
    return GroupStats(particle=sym, group=group, voxels=w.size, windows=int(on.sum()),
                      filled=filled, lo=float(w[on].min()) if on.any() else 0.0,
                      hi=float(w[on].max()) if on.any() else 0.0,
                      max_neighbour_ratio=_max_ratio(w, shape, geometry),
                      at_source=(float(w[src_idx]) if src_idx is not None and w[src_idx] > 0
                                 else None))


def _warn(rep: Report, s: Settings):
    for st in rep.stats:
        tag = f"{st.particle} {st.group}".strip()
        cov = st.windows / max(st.voxels, 1)
        if st.windows == 0:
            rep.warnings.append(f"{tag}: no windows at all (nothing scored below the error "
                                "limit)")
            continue
        if cov < 0.5 and s.holes == "analogue":
            rep.warnings.append(f"{tag}: only {100 * cov:.0f} % of voxels have a window; run "
                                "longer, raise the error limit, or fill the holes")
        if st.max_neighbour_ratio > 100:
            rep.warnings.append(f"{tag}: neighbouring windows differ by up to "
                                f"{st.max_neighbour_ratio:.3g}×; a cap (e.g. 10) avoids "
                                "split bursts at those boundaries")
        if st.lo > 0 and st.hi / st.lo > 1e12:
            rep.warnings.append(f"{tag}: the windows span {np.log10(st.hi / st.lo):.0f} "
                                "decades; a lower power flattens them")


# =============================================================================== file
def write(mesh, path: str) -> str:
    """Write weight windows as an MCNP wwinp file; returns its path."""
    from mcnpviz import wwio
    path = os.path.expanduser(path)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    wwio.write(mesh, path)
    return path


# =============================================================================== deck link
def link(text: str, particles: Sequence[int]) -> Tuple[str, List[str]]:
    """Set SWITCHN = −1 (lower bounds from the wwinp file) on WWP:p for each particle,
    keeping the card's other entries (defaults 5 3 5 0 where empty). Returns (new text,
    notes about cards that the file now overrides)."""
    from ..deck import cardio
    notes = []
    for p in particles:
        sym = particle_symbol(p).upper()
        head = f"WWP:{sym}"
        toks = cardio.get(text, head)
        vals, extra = cardio.read_positional(toks, 10)
        defaults = ["5", "3", "5", "0"]
        vals = [v if v not in ("", None) else (defaults[i] if i < 4 else "") for i, v in
                enumerate(vals)]
        vals[4] = "-1"
        text = cardio.put(text, head, cardio.write_positional(vals, extra), after=["WWP"])
        for other in (f"WWE:{sym}", f"WWT:{sym}"):
            if cardio.get(text, other):
                notes.append(f"{other} is in the deck: the file's own groups are used, so it "
                             "can go")
        if re.search(rf"^\s*wwn\d+:{sym}\b", text, re.I | re.M):
            notes.append(f"WWN:{sym} cards are in the deck: they are not used with SWITCHN = −1")
    return text, notes


def file_particles(path: str) -> List[int]:
    """Particle numbers with windows in a wwinp / wwout file (header only)."""
    with open(os.path.expanduser(path), "r", errors="replace") as fh:
        head = fh.readline().split()
        iv, ni = int(head[1]), int(head[2])
        vals: List[int] = []
        need = ni * (2 if iv == 2 else 1)
        while len(vals) < need:
            line = fh.readline()
            if not line:
                break
            vals += [int(float(v)) for v in line.split()]
    ne = vals[ni:2 * ni] if iv == 2 else vals[:ni]
    return [i + 1 for i, n in enumerate(ne) if n > 0]


def run_line(deck_path: Optional[str], ww_path: str) -> str:
    """The MCNP command that reads this file as the weight windows."""
    deck = os.path.basename(deck_path) if deck_path else "<deck>.i"
    ww = os.path.abspath(os.path.expanduser(ww_path))
    if deck_path:
        try:
            rel = os.path.relpath(ww, os.path.dirname(os.path.abspath(deck_path)))
            if not rel.startswith(".."):
                ww = rel
        except ValueError:                          # another drive (Windows)
            pass
    if os.path.basename(ww) == "wwinp" and os.path.dirname(ww) in ("", "."):
        return f"mcnp6 i={deck}            (wwinp is MCNP's default name)"
    return f"mcnp6 i={deck} wwinp={ww}"


def linked(text: str) -> List[str]:
    """Particles whose WWP card reads the wwinp file."""
    from ..deck import cardio
    out = []
    for c in cardio.data_cards(text or "").values():
        h = cardio.head_of(c).upper()
        if h.startswith("WWP:"):
            vals, _ = cardio.read_positional(cardio.get(text, h), 10)
            if (vals[4] or "").strip() == "-1":
                out.append(h.split(":", 1)[1].lower())
    return out
