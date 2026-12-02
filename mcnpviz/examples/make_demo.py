"""
Write a demo data set for the viewer: one pin cell, described three ways.

    python examples/make_demo.py            -> examples/demo/

    pincell.i            CSG input deck (fuel, cladding, a steel ball, a water box)
    pincell.ir.h5        runtape with two FMESH tallies (out=xdmf):
                           14  xyz 30x30x50, 3 energy bins + total, 8 time bins + total
                           24  rzt 15x25x8 (r, z, theta), one energy and one time bin
    pincell.eeout.h5     UM elemental edits on a tetforge mesh of the same pin
                           14  neutron flux, 3 energy bins + total, 8 time bins + total, errors
                           24  photon, no bins, no errors (ERRORS=NO)
    pincell.ip.h5        PTRAC: 150 neutron histories with capture photons

The numbers are made up (a pulse leaving the fuel, slowing down as it spreads); the
*layout* follows Appendix D of the MCNP 6.3 manual, through ``mcnpviz.testing``.
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from mcnpviz import testing                                   # noqa: E402

OUT = os.path.join(HERE, "demo")

DECK = """pin cell demo for mcnpviz (cm)
1  1 -10.4   -10                  imp:n,p=1  $ fuel
2  2 -6.55   -11 12               imp:n,p=1  $ cladding tube
3  3 -7.9    -13                  imp:n,p=1  $ steel ball
4  4 -1.0    -14 #1 #2 #3         imp:n,p=1  $ water
5  0          14                  imp:n,p=0  $ outside

10 RCC 0 0 -2.0   0 0 4.0   0.50
11 RCC 0 0 -2.2   0 0 4.4   0.56
12 RCC 0 0 -2.2   0 0 4.4   0.50
13 SPH 0.95 0.95 1.4  0.30
14 RPP -1.5 1.5  -1.5 1.5  -2.5 2.5

mode n p
m1  92235.80c 0.05  92238.80c 0.95  8016.80c 2.0
m2  40000.66c 1.0
m3  26056.80c 1.0
m4  1001.80c 2.0  8016.80c 1.0
sdef pos=0 0 0 erg=2.0 tme=0
fmesh14:n geom=xyz origin=-1.5 -1.5 -2.5
          imesh=1.5 iints=30  jmesh=1.5 jints=30  kmesh=2.5 kints=50
          emesh=1e-6 0.1 20   tmesh=0 0.5 1 2 3 5 8 12
          out=xdmf
fmesh24:n geom=rzt origin=0 0 -2.5  axs=0 0 1  vec=1 0 0
          imesh=1.5 iints=15  jmesh=5 jints=25  kmesh=1 kints=8
          out=xdmf
ptrac file=hdf5 max=-150
nps 150
"""

E_EDGES = np.array([0.0, 1e-6, 0.1, 20.0])
T_EDGES = np.array([-1e36, 0.0, 0.5, 1.0, 2.0, 3.0, 5.0, 8.0, 12.0])      # shakes


def field(P, t_lo, t_hi):
    """Made-up flux [time bin, energy bin, point] at points P (cm)."""
    r = np.linalg.norm(P, axis=1)
    rho = np.hypot(P[:, 0], P[:, 1])
    base = np.exp(-r / 0.9) / (r + 0.25)
    base *= 1.0 + 0.5 * np.exp(-np.linalg.norm(P - [0.95, 0.95, 1.4], axis=1) / 0.3)   # ball
    base *= np.where(rho < 0.5, 1.6, 1.0)                                               # fuel
    fast = np.exp(-r / 0.7)
    therm = 1.0 - np.exp(-r / 1.2)
    spec = np.stack([therm, 1.0 - fast - 0.5 * therm, fast]).clip(0.02)
    spec /= spec.sum(0)
    out = np.zeros((t_lo.size, 3, P.shape[0]))
    for k, (a, b) in enumerate(zip(t_lo, t_hi)):
        if b <= 0:
            continue                                     # the (-inf, 0) dummy bin
        tm = 0.5 * (max(a, 0.0) + b)
        shell = np.exp(-((r - 0.35 * tm) / (0.45 + 0.08 * tm)) ** 2) * np.exp(-tm / 6)
        out[k] = (b - max(a, 0.0)) * shell * base * spec
    return out


def errors(values, P, rng):
    """Relative errors growing away from the source; no score where they would pass 1."""
    r = np.linalg.norm(P, axis=1)
    rel = 0.006 * (1 + (r / 0.6) ** 2) / np.sqrt(values / values.max() + 1e-3) ** 0.5
    rel = rel * rng.uniform(0.8, 1.25, values.shape)
    zero = rel > 1.0
    values = np.where(zero, 0.0, values)
    return values, np.where(zero, 0.0, rel)


def with_totals(v):
    """[t, e, n] -> with an energy total and a time total appended (last on each axis)."""
    v = np.concatenate([v, v.sum(1, keepdims=True)], 1)
    return np.concatenate([v, v.sum(0, keepdims=True)], 0)


def totals_with_errors(v, er):
    """Totals of values and of relative errors (independent bins: absolute errors add in
    quadrature)."""
    vt = with_totals(v)
    var = with_totals((v * er) ** 2)
    with np.errstate(divide="ignore", invalid="ignore"):
        et = np.where(vt > 0, np.sqrt(var) / vt, 0.0)
    return vt, et


def runtape(path, rng):
    xs, ys, zs = np.linspace(-1.5, 1.5, 31), np.linspace(-1.5, 1.5, 31), np.linspace(-2.5, 2.5, 51)
    C = np.stack(np.meshgrid(*(0.5 * (e[1:] + e[:-1]) for e in (xs, ys, zs)), indexing="ij"),
                 -1).reshape(-1, 3)
    v = field(C, T_EDGES[:-1], T_EDGES[1:])
    v, er = errors(v, C, rng)
    shape = (T_EDGES.size, E_EDGES.size, 30, 30, 50)
    mean, rel = (a.reshape(shape) for a in totals_with_errors(v, er))
    xyz = dict(id=14, geometry="xyz", edges=(xs, ys, zs), energy=E_EDGES, time=T_EDGES,
               mean=mean, rel_err=rel)
    # rzt: r 0-1.5, z 0-5 above the origin (0, 0, -2.5), 8 theta bins
    re, ze, te = np.linspace(0, 1.5, 16), np.linspace(0, 5, 26), np.linspace(0, 1, 9)
    R, Z, T = np.meshgrid(0.5 * (re[1:] + re[:-1]), 0.5 * (ze[1:] + ze[:-1]),
                          0.5 * (te[1:] + te[:-1]), indexing="ij")
    Pc = np.stack([R * np.cos(2 * np.pi * T), R * np.sin(2 * np.pi * T), Z - 2.5], -1).reshape(-1, 3)
    vc = field(Pc, np.array([0.0]), np.array([12.0])).sum(1, keepdims=True)
    vc, ec = errors(vc, Pc, rng)
    cyl = dict(id=24, geometry="cyl", edges=(re, ze, te), energy=np.array([0.0, 20.0]),
               time=np.array([-1e36, 1e36]), mean=vc.reshape(1, 1, 15, 25, 8),
               rel_err=ec.reshape(1, 1, 15, 25, 8), origin=(0, 0, -2.5))
    testing.write_runtape(path, [xyz, cyl])


def eeout(path, rng):
    sys.path.insert(0, os.path.join(HERE, "..", "..", "tetforge"))
    import tetforge as tf
    mesh = tf.mesh(tf.load(os.path.join(HERE, "..", "..", "tetforge", "examples", "data",
                                        "pincell.3mf")), h_max=6, h_min=1.0, cells_across=1,
                   verbose=False)
    P = mesh.points * 0.1                                      # mm -> cm
    cells = []
    mats = {"water": (4, 1.0), "clad": (2, 6.55), "fuel": (1, 10.4), "ball": (3, 7.9)}
    C = P[mesh.tets].mean(1)
    v = field(C, T_EDGES[1:-1], T_EDGES[2:])                   # EMBTB uppers: 0.5 ... 12
    v, er = errors(v, C, rng)
    vt, et = totals_with_errors(v, er)
    photon = 0.3 * vt[-1, -1] * (0.2 + np.hypot(C[:, 0], C[:, 1]))
    for r, name in enumerate(mesh.region_names, 1):
        sel = np.flatnonzero(mesh.region == r)
        used, local = np.unique(mesh.tets[sel], return_inverse=True)
        conn = local.reshape(-1, 4)
        edits = {}
        e_up = E_EDGES[1:]
        t_up = T_EDGES[2:]
        for ti in range(vt.shape[0]):
            for ei in range(vt.shape[1]):
                es = "energy_total" if ei == 3 else f"energy_bin_{ei + 1}"
                ts = "time_total" if ti == t_up.size else f"time_bin_{ti + 1}"
                attrs = {"comment": np.bytes_("demo flux".ljust(128))}
                if ei < 3:
                    attrs["bin_energy_upper"] = float(e_up[ei])
                if ti < t_up.size:
                    attrs["bin_time_upper"] = float(t_up[ti])
                edits[f"edit_14_particle_1_{es}_{ts}"] = (vt[ti, ei, sel], et[ti, ei, sel], attrs)
        edits["edit_24_particle_2"] = (photon[sel], None, {})
        m, rho = mats[name]
        cells.append(dict(name=f"{name}_{r}", part=name, cell_id=10 + r, material=m, density=rho,
                          nodes=P[used], blocks=[(6, conn)], edits=edits))
    testing.write_eeout(path, cells, histories=10_000_000)


def ptrac(path, rng, n_hist=150):
    lo, hi = np.array([-1.5, -1.5, -2.5]), np.array([1.5, 1.5, 2.5])

    def cell_of(p):
        rho = np.hypot(p[0], p[1])
        if rho < 0.5 and abs(p[2]) < 2.0:
            return 1
        if 0.5 <= rho < 0.56 and abs(p[2]) < 2.2:
            return 2
        if np.linalg.norm(p - [0.95, 0.95, 1.4]) < 0.3:
            return 3
        return 4

    def walk(p, e, t, particle, events, bank, mfp):
        while True:
            u = rng.normal(size=3)
            u /= np.linalg.norm(u)
            step = rng.exponential(mfp)
            q = p + step * u
            if np.any(q < lo) or np.any(q > hi):            # leaves the box: escape
                s = np.min(np.where(u > 0, (hi - p) / np.where(u > 0, u, 1), np.where(
                    u < 0, (lo - p) / np.where(u < 0, u, 1), np.inf)))
                q = p + s * u
                events.append(dict(kind="termination", x=q[0], y=q[1], z=q[2], energy=e,
                                   time=t + s / (1.4 * np.sqrt(e) + 0.3), cell=cell_of(p),
                                   particle=particle, dir=u))
                return
            t = t + step / (1.4 * np.sqrt(e) + 0.3)
            p = q
            if particle == 1 and rng.random() < 0.12:        # capture
                events.append(dict(kind="termination", x=p[0], y=p[1], z=p[2], energy=e, time=t,
                                   cell=cell_of(p), particle=1, dir=u))
                bank.append((p.copy(), 2.2, t, 2))          # capture gamma
                return
            e = e * (rng.uniform(0.15, 0.7) if particle == 1 else rng.uniform(0.5, 0.9))
            events.append(dict(kind="collision", x=p[0], y=p[1], z=p[2], energy=e, time=t,
                               cell=cell_of(p), particle=particle, dir=u))
            if particle == 1 and rng.random() < 0.08:
                bank.append((p.copy(), 0.5 + 3 * rng.random(), t, 2))       # (n, n'g)
            if e < (1e-8 if particle == 1 else 1e-3):
                events.append(dict(kind="termination", x=p[0], y=p[1], z=p[2], energy=e,
                                   time=t, cell=cell_of(p), particle=particle, dir=u))
                return

    hist = {}
    for nps in range(1, n_hist + 1):
        rr, ph, z = 0.5 * np.sqrt(rng.random()), 2 * np.pi * rng.random(), rng.uniform(-2, 2)
        p0 = np.array([rr * np.cos(ph), rr * np.sin(ph), z])
        ev = [dict(kind="source", x=p0[0], y=p0[1], z=p0[2], energy=2.0, time=0.0, cell=1,
                   particle=1)]
        bank = []
        walk(p0, 2.0, 0.0, 1, ev, bank, 0.35)
        while bank:                                          # banked tracks, last in first out
            p, e, t, part = bank.pop()
            ev.append(dict(kind="bank", x=p[0], y=p[1], z=p[2], energy=e, time=t,
                           cell=cell_of(p), particle=part))
            walk(p, e, t, part, ev, bank, 1.2)
        hist[nps] = ev
    testing.write_ptrac(path, hist)


def main():
    os.makedirs(OUT, exist_ok=True)
    rng = np.random.default_rng(7)
    with open(os.path.join(OUT, "pincell.i"), "w") as f:
        f.write(DECK)
    runtape(os.path.join(OUT, "pincell.ir.h5"), rng)
    ptrac(os.path.join(OUT, "pincell.ip.h5"), rng)
    eeout(os.path.join(OUT, "pincell.eeout.h5"), rng)
    print("wrote", sorted(os.listdir(OUT)))


if __name__ == "__main__":
    main()
