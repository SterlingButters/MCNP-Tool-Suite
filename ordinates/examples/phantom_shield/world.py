"""The 3-D test world for checks 2 and 3: a concrete block holding a point source, a void
room with a concrete side wall, and four places a 10 cm steel shield (40 x 40 cm) could go."""
import numpy as np

import xsdata as X

xe = np.array([0, 5, 10, 15, 20, 25, 30, 32, 42, 43, 50, 60, 61, 70, 80, 85, 90, 91, 95,
               100, 110, 120], float)
ye = np.array([-60, -40, -20, -5, 5, 10, 20, 25, 29, 30, 35, 40, 50, 60], float)
ze = np.array([-40, -20, -5, 5, 20, 40], float)
SOURCE = (15.0, 0.0, 0.0)
D = 10.0                       # shield thickness


def cells(e, lo, hi):
    """Index range of the cells between coordinates lo and hi (must be edges)."""
    i0 = int(np.flatnonzero(np.isclose(e, lo))[0])
    i1 = int(np.flatnonzero(np.isclose(e, hi))[0])
    return i0, i1


def base_mat():
    nx, ny, nz = xe.size - 1, ye.size - 1, ze.size - 1
    m = np.full((nz, ny, nx), X.VOID, np.int64)
    cx = 0.5 * (xe[1:] + xe[:-1]); cy = 0.5 * (ye[1:] + ye[:-1])
    m[:, :, cx < 30] = X.CONCRETE
    m[:, (cy > 50)[:, None] & (cx > 30)[None, :]] = X.CONCRETE
    return m


def put(m, box, material):
    (x0, x1), (y0, y1), (z0, z1) = box
    i0, i1 = cells(xe, x0, x1); j0, j1 = cells(ye, y0, y1); k0, k1 = cells(ze, z0, z1)
    m = m.copy()
    m[k0:k1, j0:j1, i0:i1] = material
    return m


# placements: shield box, plane (axis, coordinate, sign = direction particles travel to
# enter it), patch on the plane (two other coordinates in the order of mc3d: axis x -> (y,
# z), y -> (z, x), z -> (x, y)), detector box just behind the shield behind the patch
PLACES = {
    "P1 facing the source": dict(shield=((50, 60), (-20, 20), (-20, 20)), axis=0, at=50, sign=+1,
                                 lo=(-5, -5), hi=(5, 5), det=((60, 61), (-5, 5), (-5, 5))),
    "P2 off axis, by the wall": dict(shield=((80, 90), (10, 50), (-20, 20)), axis=0, at=80, sign=+1,
                                     lo=(25, -5), hi=(35, 5), det=((90, 91), (25, 35), (-5, 5))),
    "P3 facing the side wall": dict(shield=((70, 110), (30, 40), (-20, 20)), axis=1, at=40, sign=-1,
                                    lo=(-5, 85), hi=(5, 95), det=((85, 95), (29, 30), (-5, 5))),
    "P4 2 cm from the source block": dict(shield=((32, 42), (-20, 20), (-20, 20)), axis=0, at=32, sign=+1,
                                          lo=(-5, -5), hi=(5, 5), det=((42, 43), (-5, 5), (-5, 5))),
}


def det_cells(det):
    (x0, x1), (y0, y1), (z0, z1) = det
    return (*cells(xe, x0, x1), *cells(ye, y0, y1), *cells(ze, z0, z1))


def det_volume(det):
    return np.prod([b - a for a, b in det])


def node(axis, at):
    return int(np.flatnonzero(np.isclose((xe, ye, ze)[axis], at))[0])
