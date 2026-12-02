"""
MPI-parallel meshing for large assemblies (mpi4py).

Run it with one process per core (or per node), e.g.::

    mpiexec -n 8 python -c "import tetforge as tf; from tetforge.parallel import mesh_mpi; \
        M = mesh_mpi('assembly.3mf', h_max=3, h_min=0.5); M and M.save('assembly.npz')"

Every rank runs the same script; the finished mesh is returned on rank 0 (``None`` on the
others).

How it works (domain decomposition with overlap)
------------------------------------------------
1. Split    -- the model's bounding box is cut into one box per rank by recursive
               bisection, placing each cut so the boxes get about the same amount of work
               (estimated from surface area and volume over the expected element size).
2. Mesh     -- every rank runs the normal pipeline (repair ... smoothing) on its box grown
               by a *halo* (a few h_max), using only the bodies that reach into it.  This is
               where nearly all the time goes, and the ranks do it independently.
3. Exchange -- each rank keeps the points that fall inside its own box and sends them to
               the neighbours whose grown box they fall in.  Points from two ranks that
               ended up too close together across a cut are thinned by a rule every rank
               applies identically.
4. Rebuild  -- every rank re-tetrahedralizes its own points plus the received ones on one
               integer grid shared by all ranks.  The key fact: a Delaunay tetrahedron
               depends only on the points near it (its circumsphere is empty), so near a cut,
               where both ranks hold exactly the same points, both build the *same* tets.
               Each tet is then kept by exactly one rank (the one owning its centroid), and
               the pieces fit together without any stitching.
5. Polish   -- sliver removal runs on every rank, but points within a *band* around the
               cuts are frozen, so the shared tets stay identical; only tets with a point
               interior to a rank can change, and only that rank keeps them.
6. Gather   -- nodes (by global id) and tets are collected on rank 0.

Limits of this prototype: the final mesh is assembled in rank 0's memory, and the gather
pickles each rank's piece (fine up to roughly 100M tets).  The halo work is done twice.
"""
from __future__ import annotations

import time

import numpy as np

from ._kernels import cross_owner_drop
from .delaunay import L as _GRID
from .mesher import ALPHA, VOLUME, Mesher
from .model import Mesh, Model


def _box_overlap(lo, hi, blo, bhi):
    return np.all((blo <= hi) & (bhi >= lo), axis=-1)


def _work_samples(model, h_max, h_min, cells_across, rng):
    """Points weighted by the expected number of mesh vertices around them."""
    X, W = [], []
    for b in model.bodies:
        V, F = b.vertices, b.faces
        A, B, C = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
        area = 0.5 * np.linalg.norm(np.cross(B - A, C - A), axis=1)
        At = max(area.sum(), 1e-300)
        vol = abs(b.volume)
        h = min(b.size or np.inf, b.surface_size or np.inf, h_max,
                max(2.0 * vol / At / max(cells_across, 1e-9), h_min))
        h = max(h, h_min)
        X.append((A + B + C) / 3)
        W.append(area / h ** 2)
        lo, hi = V.min(0), V.max(0)
        m = 16
        X.append(lo + rng.random((m, 3)) * (hi - lo))
        W.append(np.full(m, vol / h ** 3 / m))
    return np.vstack(X), np.concatenate(W)


def _rcb(X, w, lo, hi, k):
    """Recursive coordinate bisection of the box (lo, hi) into k boxes of equal weight."""
    if k == 1:
        return [(lo.copy(), hi.copy())]
    ax = int(np.argmax(hi - lo))
    k1 = k // 2
    x = X[:, ax]
    if x.size:
        o = np.argsort(x)
        cw = np.cumsum(w[o])
        c = x[o][min(np.searchsorted(cw, cw[-1] * k1 / k), x.size - 1)]
    else:
        c = lo[ax] + (hi[ax] - lo[ax]) * k1 / k
    span = hi[ax] - lo[ax]
    c = float(np.clip(c, lo[ax] + 0.05 * span, hi[ax] - 0.05 * span))
    left = x < c
    h1, l2 = hi.copy(), lo.copy()
    h1[ax] = l2[ax] = c
    return _rcb(X[left], w[left], lo, h1, k1) + _rcb(X[~left], w[~left], l2, hi, k - k1)


def _in_box(X, lo, hi):
    return np.all((X >= lo) & (X < hi), axis=1)


def mesh_mpi(model, comm=None, halo=3.0, band=1.0, verbose=True, **opts):
    """Mesh ``model`` (a Model or a file path every rank can read) on all ranks of ``comm``
    (default MPI.COMM_WORLD).  Accepts the same options as :func:`tetforge.mesh`.

    halo  width of the overlap each rank meshes beyond its own box, in units of h_max
    band  width of the frozen band around each cut, in units of h_max (must stay well
          below ``halo``)
    Returns the Mesh on rank 0 and None elsewhere."""
    from mpi4py import MPI
    from .io import load
    from .mesher import mesh as serial_mesh

    comm = comm or MPI.COMM_WORLD
    rank, size = comm.rank, comm.size
    if isinstance(model, str):
        model = load(model)
    defaults = dict(h_max=None, h_min=None, curvature_angle=15.0, cells_across=2.0,
                    gradation=0.3, feature_angle=35.0, surface_tol=0.1, max_radius_edge=2.0,
                    min_dihedral=10.0, smooth=1, gap_tol=None, max_points=3_000_000, seed=0,
                    verbose=verbose)
    unknown = set(opts) - set(defaults)
    if unknown:
        raise TypeError(f"unknown options: {sorted(unknown)}")
    o = {**defaults, **opts}
    if size == 1:
        return serial_mesh(model, **o)
    t0 = time.time()

    def log(msg):
        if verbose and rank == 0:
            print(f"[tetforge-mpi {time.time() - t0:7.2f}s] {msg}", flush=True)

    glo, ghi = model.bbox
    diag = float(np.linalg.norm(ghi - glo))
    o["h_max"] = float(o["h_max"] or diag / 20)
    o["h_min"] = float(o["h_min"] or o["h_max"] / 50)
    h_max = o["h_max"]
    H, Bf = halo * h_max, band * h_max
    pad = 1e-3 * diag
    olo, ohi = glo - pad, ghi + pad                       # outer box of the decomposition

    # 1. split ----------------------------------------------------------------
    if rank == 0:
        Xw, ww = _work_samples(model, h_max, o["h_min"], o["cells_across"],
                               np.random.default_rng(0))
        boxes = _rcb(Xw, ww, olo, ohi, size)
    else:
        boxes = None
    boxes = comm.bcast(boxes, root=0)
    blo = np.array([b[0] for b in boxes])
    bhi = np.array([b[1] for b in boxes])
    lo, hi = blo[rank], bhi[rank]
    Elo, Ehi = np.maximum(blo - H, olo), np.minimum(bhi + H, ohi)      # grown boxes
    log(f"{size} ranks, {len(model)} bodies, halo {H:.4g}, frozen band {Bf:.4g}")

    # 2. mesh my grown box -------------------------------------------------------
    bb = np.array([[b.vertices.min(0), b.vertices.max(0)] for b in model.bodies])
    sel = np.flatnonzero(_box_overlap(Elo[rank], Ehi[rank], bb[:, 0], bb[:, 1]))
    if sel.size == 0:
        raise RuntimeError(f"rank {rank}: no bodies reach into its box")
    sub = Model([model.bodies[i] for i in sel], unit=model.unit)
    M = Mesher(sub, **{**o, "verbose": verbose and rank == 0})
    M.roi = (Elo[rank], Ehi[rank])
    M.sync_gap = lambda g: comm.allreduce(g, op=MPI.MIN)
    M.generate()
    t_gen = time.time() - t0
    log(f"rank 0 local pipeline done ({t_gen:.1f}s)")

    # 3. exchange -------------------------------------------------------------------
    t1 = time.time()
    D = M.D
    vid = np.flatnonzero(M.vkind[: D.nv] >= 0)
    vid = vid[vid >= 4]
    X = M.vpos[vid]
    own = _in_box(X, lo, hi)
    vid, X = vid[own], X[own]
    kind = M.vkind[vid]
    reg = M.vreg[vid]
    reg = np.where(reg > 0, sel[np.maximum(reg - 1, 0)] + 1, 0)          # global region ids
    h = M.h_at(X)
    counts = comm.allgather(vid.size)
    gid = int(np.sum(counts[:rank])) + np.arange(vid.size)
    send = []
    for s in range(size):
        m = np.all((X >= Elo[s]) & (X <= Ehi[s]), axis=1) if s != rank else np.zeros(X.shape[0], bool)
        send.append((X[m], kind[m], reg[m], h[m], gid[m]))
    recv = comm.alltoall(send)
    owner = np.concatenate([np.full(vid.size, rank)] + [np.full(r[0].shape[0], s)
                                                         for s, r in enumerate(recv)])
    PX = np.vstack([X] + [r[0] for r in recv])
    Pk = np.concatenate([kind] + [r[1] for r in recv])
    Pr = np.concatenate([reg] + [r[2] for r in recv])
    Ph = np.concatenate([h] + [r[3] for r in recv])
    Pg = np.concatenate([gid] + [r[4] for r in recv])
    nown = vid.size
    # points of two ranks that crowd each other across a cut: thin them identically
    drop = np.zeros(PX.shape[0], np.bool_)
    cross_owner_drop(PX, 0.6 * ALPHA * Ph, owner.astype(np.int64), Pk.astype(np.int64), drop)
    # the shared Delaunay grid (identical on every rank) must not merge two points
    dlo, dhi = glo - 0.1 * diag, ghi + 0.1 * diag
    G = np.rint((PX - dlo) / (float(np.max(dhi - dlo)) / (_GRID - 1))).astype(np.int64)
    o_ = np.lexsort((Pg, G[:, 2], G[:, 1], G[:, 0]))
    dup = np.zeros(PX.shape[0], bool)
    dup[o_[1:]] = np.all(G[o_[1:]] == G[o_[:-1]], axis=1)
    keep = ~(drop | dup)
    n_drop = int((~keep[:nown]).sum())

    # 4. rebuild on the shared grid ----------------------------------------------------
    g2l = np.zeros(len(model) + 1, np.int64)
    g2l[sel + 1] = np.arange(1, sel.size + 1)
    M._remember_labels()
    uid = np.concatenate([M.vuid[vid], M._uids(PX.shape[0] - nown)])
    M.dt_box = (dlo, dhi)
    M.roi = None
    M._build(PX[keep], Pk[keep], g2l[Pr[keep]], uid[keep], prio=Pg[keep])   # same ties everywhere
    log(f"rank 0: rebuilt with {int(keep.sum())} points ({nown} own), labels "
        f"{M.timings.get('labeling', 0):.1f}s total so far")
    # Delaunay vertex -> global id / owner
    D = M.D
    us = np.argsort(uid[keep])
    ukeep = uid[keep][us]
    j = np.clip(np.searchsorted(ukeep, M.vuid[: D.nv]), 0, ukeep.size - 1)
    known = (M.vuid[: D.nv] >= 0) & (ukeep[j] == M.vuid[: D.nv])
    v_gid = np.full(D.nv, -1, np.int64)
    v_own = np.full(D.nv, -1, np.int64)
    v_gid[known] = Pg[keep][us][j[known]]
    v_own[known] = owner[keep][us][j[known]]
    # vertex classes: interior to a rank (beyond the band around its cuts) or frozen
    Pv = M.vpos[: D.nv]
    vo = np.maximum(v_own, 0)
    inner_lo = blo > olo + 1e-9 * diag                   # cut faces (not the outer boundary)
    inner_hi = bhi < ohi - 1e-9 * diag
    dl = np.where(inner_lo[vo], Pv - blo[vo], np.inf)
    dh = np.where(inner_hi[vo], bhi[vo] - Pv, np.inf)
    dcut = np.minimum(dl, dh).min(1)
    vrank = np.where(dcut >= Bf, v_own, -1)        # interior to this rank, or -1: near a cut
    vrank[v_own < 0] = size                         # (unknown vertex: never ours)
    t_exch = time.time() - t1

    # 5. polish -------------------------------------------------------------------------
    t3 = time.time()
    M._cleanup()
    log(f"rank 0: rebuild+exchange {t_exch:.1f}s, cleanup {time.time() - t3:.1f}s")
    P, Tm, region, used, movable = M._finish(vrank, rank, (lo, hi))
    ref = np.unique(Tm)                       # report only the vertices of the kept tets
    remap = np.full(used.size, -1, np.int64)
    remap[ref] = np.arange(ref.size)
    P, Tm, used, movable = P[ref], remap[Tm], used[ref], movable[ref]
    nested = [(int(sel[b]), int(sel[c])) for b, c in M._nested_pairs()]
    piece = dict(T=v_gid[used][Tm], region=sel[region - 1] + 1, gid=v_gid[used], P=P,
                 moved=movable, kind=M.vkind[used], exact=M.vpos[used],
                 timings=dict(M.timings), t_gen=t_gen, t_exch=t_exch,
                 t_all=time.time() - t0, dropped=n_drop, nested=nested,
                 reports={int(sel[i]): b.report for i, b in enumerate(M.bodies)},
                 n_local=int(D.real_tets().size))

    # 6. gather -------------------------------------------------------------------------
    pieces = comm.gather(piece, root=0)
    if rank != 0:
        return None
    gids = np.concatenate([p["gid"] for p in pieces])
    PP = np.vstack([p["P"] for p in pieces])
    ug, first = np.unique(gids, return_index=True)
    Pg_ = PP[first]
    mism = float(np.abs(PP - Pg_[np.searchsorted(ug, gids)]).max()) if gids.size else 0.0
    T = np.searchsorted(ug, np.vstack([p["T"] for p in pieces]))
    region = np.concatenate([p["region"] for p in pieces])
    # 7. seam polish: the frozen bands, now that one process holds both sides of each cut.
    # Only interior (volume) points of the bands move; surface points stay where they are.
    t2 = time.time()
    from .mesher import _min_dihedral
    from .optimize import flip32_slivers, flip_slivers, improve_slivers
    kind = np.concatenate([p["kind"] for p in pieces])[first]
    moved = np.zeros(ug.size, bool)                 # polished by some rank already
    moved[np.searchsorted(ug, gids)] |= np.concatenate([p["moved"] for p in pieces])
    seam = ~moved
    # seam vertices were kept on the shared integer grid; now that one process holds both
    # sides, put them back at their exact positions (e.g. on a CAD plane) where possible
    Ex = np.vstack([p["exact"] for p in pieces])[first]
    st = np.flatnonzero(seam[T].any(1))
    Ts = T[st]
    snap = Pg_.copy()
    Pg_[seam] = Ex[seam]
    for _ in range(20):
        X = Pg_[Ts]
        a = X[:, 0]
        bad = np.einsum("ij,ij->i", X[:, 1] - a, np.cross(X[:, 2] - a, X[:, 3] - a)) <= 0
        if not bad.any():
            break
        vb = np.unique(Ts[bad])
        Pg_[vb] = snap[vb]
    else:
        Pg_ = snap
    tgt = o["min_dihedral"]
    # work on the band only: tets with a seam vertex and everything touching them
    near = np.zeros(Pg_.shape[0], bool)
    near[T[seam[T].any(1)]] = True
    work = near[T].any(1)
    Tw, rw = T[work], region[work]
    before = int(np.sum(_min_dihedral(Pg_[Tw]) < tgt))
    nm = improve_slivers(Pg_, Tw, seam & (kind == VOLUME), target=max(tgt, 15.0),
                         rng=np.random.default_rng(o["seed"]))
    Tw, rw, n32 = flip32_slivers(Pg_, Tw, rw, target=tgt, movable=seam)
    Tw, rw, n23 = flip_slivers(Pg_, Tw, rw, target=tgt, movable=seam)
    if n32 + n23:
        nm += improve_slivers(Pg_, Tw, seam & (kind == VOLUME), target=max(tgt, 15.0),
                              iters=6, rng=np.random.default_rng(o["seed"] + 1))
    after = int(np.sum(_min_dihedral(Pg_[Tw]) < tgt))
    T = np.concatenate([T[~work], Tw])
    region = np.concatenate([region[~work], rw])
    log(f"seam polish: {nm} vertex moves, {n32 + n23} flips, tets below {tgt:g} deg: "
        f"{before} -> {after} ({time.time() - t2:.1f}s)")
    bodies = model.bodies
    mesh = Mesh(Pg_, T, region, [b.name for b in bodies], unit=model.unit,
                region_materials=[b.material for b in bodies],
                region_material_ids=[b.material_id for b in bodies],
                region_densities=[b.density for b in bodies])
    vols = np.array([b.volume for b in bodies])
    expect = vols.copy()
    for b, c in sorted({pc for p in pieces for pc in p["nested"]}):
        expect[b] -= vols[c]
    reports = {}
    for p in pieces:
        for k, v in p["reports"].items():
            reports.setdefault(k, v)
    tim = {}
    for p in pieces:
        for k, v in p["timings"].items():
            tim[k] = max(tim.get(k, 0.0), v)
    mesh.stats = {"timings": tim, "input": [reports.get(i, {}) for i in range(len(bodies))],
                  "body_volumes": vols.tolist(), "expected_volumes": expect.tolist(),
                  "h_min": o["h_min"], "h_max": h_max,
                  "mpi": {"ranks": size, "boxes": boxes, "position_mismatch": mism,
                          "tets_per_rank": [int(p["T"].shape[0]) for p in pieces],
                          "local_tets_per_rank": [p["n_local"] for p in pieces],
                          "seam_points_dropped": [p["dropped"] for p in pieces],
                          "time_local": [round(p["t_gen"], 2) for p in pieces],
                          "time_exchange": [round(p["t_exch"], 2) for p in pieces],
                          "time_total": [round(p["t_all"], 2) for p in pieces]}}
    log(f"done: {mesh.points.shape[0]} nodes, {T.shape[0]} tets; tets per rank "
        f"{mesh.stats['mpi']['tets_per_rank']}")
    return mesh
