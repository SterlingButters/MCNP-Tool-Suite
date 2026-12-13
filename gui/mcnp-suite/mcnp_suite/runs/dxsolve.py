"""The Deterministic Solve's solving and summarising (``run``, ``secondaries``), with no
import from the rest of the suite: only numpy and ordinates. So it runs here, called by
``runs.deterministic``, or on a cluster under MPI: the job folder gets this file, a
pickle of the problem (``job``) and ``main`` as its entry point.

    run(b, settings, log, ww_path) -> the result the tab shows
    job(b, settings) -> the problem as plain data (what ``main`` reads)
    python dxsolve.py dx_job.pkl     every rank solves its share of the directions
                                     (ordinates.parallel); rank 0 writes dx_result.pkl
"""
from __future__ import annotations

import pickle
import sys
import time
import types
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np

# what ``run`` and ``secondaries`` read from the problem (runs.deterministic.Built)
FIELDS = ("grid", "xs", "sources", "tallies", "notes", "cell_of", "materials", "fractions",
          "tokens", "all_tokens", "production", "reaction_names", "wgrid")


def _tets(b) -> bool:
    return getattr(b.grid, "kind", "grid") != "grid"


def size_text(b) -> str:
    """The mesh solved on: "20×20×20 voxels" or "12,345 tets"."""
    g = b.grid
    return f"{g.ncell:,} tets" if _tets(b) else f"{g.nx}×{g.ny}×{g.nz} voxels"


def run(b, settings: dict, log: Callable = print, ww_path: Optional[str] = None) -> dict:
    """Solve and summarise. Forward: the tallies; CADIS / FW-CADIS: the .ww file."""
    import ordinates as od
    mode = settings["mode"]
    tets = _tets(b)
    opts = dict(quad=settings["quadrature"], pn=int(settings["pn"]),
                scheme=settings.get("scheme_tets", "ld") if tets else settings["scheme"],
                solver=settings["solver"],
                accel=settings.get("accel") or None, tol=float(settings["tol"]),
                fission=bool(settings.get("fission", True)),
                groups="krylov" if settings["solver"] != "si" else "gs")
    t0 = time.time()
    notes = list(b.notes)
    if not b.sources:
        raise ValueError("no source")
    wgrid = getattr(b, "wgrid", None)
    if mode == "forward":
        if not b.tallies:
            raise ValueError("pick at least one tally to estimate")
        extrap = bool(settings.get("extrapolate"))
        if extrap and tets:
            notes.append("extrapolation halves voxels: not done on a tet mesh")
            extrap = False
        log(f"forward solve: {size_text(b)} × {b.xs.G} groups"
            + (" (and again with every voxel halved)" if extrap else ""))
        fn = od.forward_extrapolated if extrap else od.forward
        f = fn(b.grid, b.xs, b.sources, b.tallies, **opts)
        rows = []
        for r in f.tallies.values():
            rows.append({"tally": r.tally.name, "kind": r.tally.mcnp, "value": r.value,
                         "error": r.parts.get("error"),
                         "bins": [float(v) for v in r.bins],
                         "edges": None if r.edges is None else [float(e) for e in r.edges],
                         "notes": r.notes})
        sol = f.solution
        return {"mode": mode, "tallies": rows, "sweeps": sol.sweeps,
                "seconds": time.time() - t0, "balance": sol.balance["relative"],
                "notes": notes + f.notes + sol.notes, "converged": sol.converged,
                "phi": _flux_summary(sol, wgrid), "text": f.table()}
    method = "cadis" if mode == "cadis" else "fw-cadis"
    if not b.tallies:
        raise ValueError("pick the tally (CADIS) or tallies (FW-CADIS) to aim at")
    if method == "cadis" and len(b.tallies) > 1:
        raise ValueError("CADIS aims at one tally: pick one, or use FW-CADIS")
    log(f"{method.upper()}: adjoint solve, {size_text(b)} × {b.xs.G} groups")
    w = od.weight_windows(b.grid, b.xs, b.sources, b.tallies, method=method,
                          ratio=float(settings["ratio"]), grid=wgrid if tets else None,
                          **opts)
    path = None
    bins = int(settings["ww_bins"]) if settings.get("ww_bins") else None
    if ww_path:
        log("writing the weight windows" + (f" (at most {bins} energy bins per particle)"
                                            if bins else ""))
        path = w.write(ww_path, max_bins=bins)
    sol = w.adjoint
    lo = w.cadis.lower
    pos = lo[lo > 0]
    phi = _flux_summary(sol, wgrid)
    out = {"mode": mode, "path": path, "estimate": w.estimate, "sweeps": sol.sweeps
           + (w.forward.solution.sweeps if w.forward else 0),
           "seconds": 0.0, "balance": sol.balance["relative"],
           "notes": notes + w.notes + sol.notes, "converged": sol.converged,
           "range": [float(pos.min()), float(pos.max())] if pos.size else None,
           "covered": float((lo > 0).mean()), "phi": phi,
           "estimate_of": [t.name for t in b.tallies], "ww_bins": bins,
           "imp": importance(w)}
    if settings.get("secondaries") and set(b.xs.particles or []) >= {"n", "p"} and tets:
        out["notes"].append("the secondary-photon analysis needs the voxel mesh: not done")
    elif settings.get("secondaries") and set(b.xs.particles or []) >= {"n", "p"}:
        sec, fields = secondaries(b, w, opts, log)
        out["secondary"] = sec
        phi["fields"] = fields
        out["sweeps"] += sec.pop("sweeps", 0)
    out["seconds"] = time.time() - t0
    return out


def phantom(b, bodies, region, settings: dict, log: Callable = print,
            ww_path: Optional[str] = None) -> dict:
    """Weight windows for bodies that could be anywhere in ``region`` (voxel mask of the
    problem ``b``): each body (name, Built of its deck, provenance) gets its response
    function from one adjoint solve of its own (``ordinates.phantom``), and FW-CADIS over
    the region's voxels, one tally per body, converges what would get into them."""
    import ordinates as od
    from ordinates import phantom as ph
    from ordinates import tally as T
    if _tets(b):
        raise ValueError("a phantom solve needs the voxel mesh")
    if not b.sources:
        raise ValueError("no source")
    if not bodies:
        raise ValueError("add a phantom to aim at")
    region = np.asarray(region, bool)
    if not region.any():
        raise ValueError("no voxel of the mesh lies where the phantom could be")
    t0 = time.time()
    opts = dict(pn=int(settings["pn"]), scheme=settings["scheme"], solver=settings["solver"],
                accel=settings.get("accel") or None, tol=float(settings["tol"]),
                groups="krylov" if settings["solver"] != "si" else "gs")
    notes = list(b.notes)
    rfs, out_bodies, sweeps = [], [], 0
    for name, bb, prov in bodies:
        t = bb.tallies[0]
        R = T.response_array(t, bb.xs) * T.energy_weight(t, bb.xs)[None, :]
        tgt = np.zeros(bb.grid.ncell, bool)
        c = np.asarray(t.cells)
        tgt[np.flatnonzero(c) if c.dtype == bool else c] = True
        log(f"{name}: response function, {bb.grid.nx}×{bb.grid.ny}×{bb.grid.nz} voxels, "
            f"{settings.get('body_quadrature') or 'qr8x8'}")
        rf = ph.response_function(bb.grid, bb.xs, tgt, R,
                                  quad=settings.get("body_quadrature") or "qr8x8", **opts)
        sweeps += rf.solution.sweeps
        rfs.append(rf)
        abar = rf.isotropic()
        out_bodies.append({
            "name": name, "abar": abar.tolist(), "bounds": rf.bounds.tolist(),
            "particles": list(bb.xs.particles or []),
            "dirs": rf.dirs.astype(np.float32), "weights": rf.weights.astype(np.float32),
            "A": rf.A.astype(np.float32),
            "volume": rf.volume, "mesh": f"{bb.grid.nx}×{bb.grid.ny}×{bb.grid.nz} voxels",
            "target": t.name, "provenance": prov,
            "notes": [f"{name}: {n_}" for n_ in bb.notes + rf.notes]})
    log(f"FW-CADIS over {int(region.sum()):,} voxels for {len(rfs)} "
        f"phantom{'s' if len(rfs) > 1 else ''}: forward, then adjoint")
    w = ph.windows(b.grid, b.xs, b.sources, region, rfs, [o["name"] for o in out_bodies],
                   ratio=float(settings["ratio"]), quad=settings["quadrature"], **opts)
    path = None
    bins = int(settings["ww_bins"]) if settings.get("ww_bins") else None
    if ww_path:
        log("writing the weight windows")
        path = w.write(ww_path, max_bins=bins)
    sol = w.adjoint
    lo = w.cadis.lower
    pos = lo[lo > 0]
    phi = _flux_summary(sol)
    fsol = w.forward.solution
    phi["fields"] = {}
    for o, rf in zip(out_bodies, rfs):
        est = ph.map_estimate(fsol, rf.isotropic(), region)
        phi["fields"][f"phantom:{o['name']}"] = est.astype(np.float32)
        o["max"] = float(est.max())
    phi["fields"]["forward"] = fsol.scalar().sum(0).astype(np.float32)
    for o in out_bodies:
        notes += o.pop("notes")
    return {"mode": "phantom", "path": path, "estimate": None,
            "sweeps": sweeps + sol.sweeps + fsol.sweeps, "seconds": time.time() - t0,
            "balance": sol.balance["relative"], "notes": notes + w.notes + sol.notes,
            "converged": sol.converged, "range": [float(pos.min()), float(pos.max())]
            if pos.size else None, "covered": float((lo > 0).mean()), "phi": phi,
            "ww_bins": bins, "imp": importance(w), "bodies": out_bodies,
            "region": int(region.sum()), "estimate_of": [o["name"] for o in out_bodies]}


def secondaries(b, w, opts: dict, log: Callable = print) -> Tuple[dict, dict]:
    """The response's secondary photons (``ordinates.secondary``): its photon part and
    neutron part, where its photons are born (cells, materials, nuclide reactions, the
    parent neutron's energy), the maps for the slice view, and PIKMT weights. Needs a
    forward solve (FW-CADIS has one; CADIS gets one here) and, when the response has a
    neutron part too, a second adjoint solve without its photon part."""
    import ordinates as od
    from ordinates import secondary as S
    notes: List[str] = []
    xs, grid = b.xs, b.grid
    n_idx = xs.groups_of("n")[0]
    has_n, has_p = S.source_parts(w.adjoint.problem)
    if not has_p:
        return ({"notes": ["the response has no photon part: secondary photons don't "
                           "count for it"], "photon_part": 0.0, "sweeps": 0}, {})
    solve_opts = {k: opts[k] for k in ("solver", "accel", "tol", "fission", "groups")
                  if k in opts}
    sweeps = 0
    if w.forward is not None:
        fwd = w.forward
    else:
        log("secondary photons: forward solve")
        fwd = od.forward(grid, xs, b.sources, [], quad=opts["quad"], pn=opts["pn"],
                         scheme=opts["scheme"], **solve_opts)
        sweeps += fwd.solution.sweeps
    phi_f = fwd.solution.scalar() / fwd.source_rate          # per source particle
    adj = w.adjoint.scalar()
    direct = None
    if has_n:
        log("secondary photons: adjoint solve without the photon part")
        d = S.direct(w.adjoint, **solve_opts)
        if d is not None:
            direct = d.scalar()
            sweeps += d.sweeps
    I, per = S.production_importance(xs, grid, adj)
    bth = S.births(xs, grid, phi_f, adj)
    total = bth["total"]
    # the response's neutron part: the importance that doesn't go through photons
    q = od.modes._sources(grid, xs, b.sources, od.make_quadrature(opts["quad"]), True)
    direct_part = float((q.per_cell[n_idx] * direct[n_idx]).sum()) / q.rate \
        if direct is not None else 0.0
    # by deck cell and by material
    by_cell: Dict[int, float] = {}
    for c, v in zip(b.cell_of, bth["per_cell"]):
        by_cell[int(c)] = by_cell.get(int(c), 0.0) + float(v)
    A, F = S.part_sums(phi_f, adj, grid, xs, b.fractions.astype(float))
    parts, all_r = list(b.production), {}
    P = S.production(xs)
    by_mat = [(b.materials[k], float((P[k] * A[k]).sum())) for k in range(A.shape[0])]
    for tab, _k, _atoms, by in parts:
        all_r.setdefault(tab, set()).update(by)
    rows = S.reactions(parts, A, F)
    weights = S.pikmt(rows, all_reactions={k: sorted(v) for k, v in all_r.items()})
    names = {t: b.tokens.get(t, t) for t in weights}
    biased = {names[t].lower() for t in weights}
    unbiased = [t for t in b.all_tokens if t.lower() not in biased]
    tokens = S.pikmt_tokens(weights, names, unbiased)
    share = (lambda v: v / total) if total > 0 else (lambda v: 0.0)
    top_r = sorted(rows.items(), key=lambda kv: -kv[1][0])[:16]
    nb = xs.groups_of("n")[1]
    # maps (per voxel): importance through photons, the photons' worth per neutron
    # collision (flux-weighted over the neutron groups), where the photons are born
    fn = phi_f[n_idx]
    with np.errstate(divide="ignore", invalid="ignore"):
        coll = np.where(fn.sum(0) > 0, (fn * per).sum(0) / fn.sum(0), 0.0)
        if direct is not None:
            via = np.clip(adj[n_idx] - direct[n_idx], 0.0, None)
            via_share = np.where(adj[n_idx].sum(0) > 0, via.sum(0) / adj[n_idx].sum(0), 0.0)
        else:
            via_share = np.where(adj[n_idx].sum(0) > 0, 1.0, 0.0)
    fields = {"via": via_share.astype(np.float32), "per_collision": coll.astype(np.float32),
              "births": (bth["per_cell"] / grid.volume).astype(np.float32),
              "forward": phi_f.sum(0).astype(np.float32)}
    if total <= 0:
        notes.append("no photon the problem's neutrons make reaches the response")
    sec = {"photon_part": total, "neutron_part": direct_part,
           "by_cell": [{"what": f"cell {c}", "share": share(v)} for c, v in
                       sorted(by_cell.items(), key=lambda kv: -kv[1])[:12] if v > 0],
           "by_material": [{"what": n_, "share": share(v)} for n_, v in
                           sorted(by_mat, key=lambda kv: -kv[1]) if v > 0],
           "by_reaction": [{"what": f"{names.get(t, t)} · {b.reaction_names.get(int(r), f"MT {int(r) // 1000} photons")} ({r})",
                            "share": share(bv),
                            "pmt": weights.get(t, {}).get(r)} for (t, r), (bv, _) in top_r
                           if bv > 0],
           "by_n": [float(v) for v in (bth["by_n"] / total if total > 0 else bth["by_n"])],
           "groups_n": [float(v) for v in nb], "pikmt": tokens,
           "biased": len(weights), "notes": notes, "sweeps": sweeps}
    return sec, fields


def importance(w) -> dict:
    """The windows as an importance map for source biasing (``source.adjoint``): per
    particle, 1 / (the window's centre weight) on the grid, (G, nz, ny, nx) float32, with
    the group bounds (MeV, descending); 0 where there is no window."""
    g = w.cadis.grid
    out = {"x": np.asarray(g.x, float), "y": np.asarray(g.y, float),
           "z": np.asarray(g.z, float), "estimate": float(w.estimate), "particles": {}}
    target = w.cadis.target()
    for p in w.particles():
        idx, bounds = w.xs.groups_of(p)
        t = target[idx]
        imp = np.where(t > 0, 1.0 / np.where(t > 0, t, 1.0), 0.0)
        out["particles"][p] = {"bounds": np.asarray(bounds, float),
                               "imp": imp.reshape(len(idx), g.nz, g.ny, g.nx)
                               .astype(np.float32)}
    return out


def _flux_summary(sol, grid=None) -> dict:
    """The energy-integrated scalar flux on the grid (a tet solution: put on ``grid``),
    for the slice plot (float32)."""
    g = sol.problem.mesh
    if g.kind != "grid":
        from ordinates.cadis import on_grid
        phi, g = on_grid(sol, grid).sum(0), grid
    else:
        phi = sol.scalar().sum(0)
    return {"shape": [g.nz, g.ny, g.nx], "x": g.x.tolist(), "y": g.y.tolist(),
            "z": g.z.tolist(), "adjoint": sol.adjoint, "key": None,
            "values": phi.astype(np.float32)}


# ============================================================================ on a cluster
def job(b, settings: dict, ww_name: Optional[str] = None) -> dict:
    """The problem and its settings as plain data for ``main`` (no library, no suite)."""
    built = {k: getattr(b, k) for k in FIELDS}
    built["grid"] = _bare(built["grid"])
    return {"built": built, "settings": dict(settings), "ww_name": ww_name}


def _bare(grid):
    """The grid without its sweep set-ups (rebuilt where it is solved)."""
    import copy
    g = copy.copy(grid)
    g._setup = {}
    return g


def main(argv=None) -> int:
    """Solve a job file on all ranks (mpi4py when it is there); rank 0 writes
    dx_result.pkl next to it (and the .ww file the job names)."""
    import os
    argv = sys.argv[1:] if argv is None else argv
    path = argv[0]
    import ordinates as od
    try:
        from mpi4py import MPI
        od.parallel.use(MPI.COMM_WORLD)
    except ImportError:
        pass
    me = od.parallel.rank()
    log = (lambda m: print(m, flush=True)) if me == 0 else (lambda m: None)
    with open(path, "rb") as fh:
        d = pickle.load(fh)
    b = types.SimpleNamespace(**d["built"])
    log(f"solving on {od.parallel.size()} rank(s)")
    t0 = time.time()
    res = run(b, d["settings"], log=log, ww_path=d.get("ww_name"))
    if me == 0:
        res["ranks"] = od.parallel.size()
        with open(os.path.join(os.path.dirname(os.path.abspath(path)), "dx_result.pkl"),
                  "wb") as fh:
            pickle.dump(res, fh)
        log(f"done in {time.time() - t0:.1f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
