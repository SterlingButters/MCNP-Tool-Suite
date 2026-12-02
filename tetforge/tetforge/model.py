"""
Core data containers: :class:`Body` (one closed triangulated surface = one region),
:class:`Model` (the bodies of one assembly) and :class:`Mesh` (the tetrahedral result).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

UNIT_TO_CM = {"um": 1e-4, "mm": 0.1, "cm": 1.0, "m": 100.0, "in": 2.54, "ft": 30.48}


@dataclass
class Body:
    """One solid body = one meshing region (MCNP: one part / pseudo-cell).

    Geometry
        vertices (n,3) float, faces (m,3) int -- a closed triangle surface (may contain
        several shells, e.g. an outer skin plus internal voids).

    Per-body settings (all optional)
        size          largest element edge length inside this body
        surface_size  largest element edge length on this body's surface
        curvature_angle  this body's own curvature_angle (see tetforge.mesh)
        cells_across     this body's own cells_across (elements through its thin walls)
        material      material name (MCNP *Material name stem); defaults to the body name
        material_id   MCNP material number; defaults to a sequential number
        density       density in g/cm^3 written to the Abaqus file
        priority      where bodies overlap, the higher priority claims the space.  Default:
                      the smaller body wins (so a part sitting inside another one is cut out
                      of it, the usual "nested" CAD export).
    """
    name: str
    vertices: np.ndarray
    faces: np.ndarray
    size: float | None = None
    surface_size: float | None = None
    curvature_angle: float | None = None
    cells_across: float | None = None
    material: str | None = None
    material_id: int | None = None
    density: float | None = None
    priority: float | None = None
    report: dict = field(default_factory=dict)

    @classmethod
    def from_triangles(cls, name, tri):
        """Build from a (m,3,3) triangle soup (e.g. STL); vertices are welded later."""
        V = tri.reshape(-1, 3)
        F = np.arange(V.shape[0], dtype=np.int64).reshape(-1, 3)
        return cls(name, V, F)

    def compacted(self):
        used = np.unique(self.faces)
        remap = np.full(self.vertices.shape[0], -1, np.int64)
        remap[used] = np.arange(used.size)
        self.vertices = self.vertices[used]
        self.faces = remap[self.faces]
        return self

    @property
    def volume(self):
        V, F = self.vertices, self.faces
        a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
        return abs(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)

    @property
    def bbox(self):
        return self.vertices.min(0), self.vertices.max(0)

    def __repr__(self):
        return (f"Body({self.name!r}, {self.vertices.shape[0]} vertices, "
                f"{self.faces.shape[0]} triangles, volume={self.volume:.6g})")


@dataclass
class Model:
    """A collection of bodies in one length unit."""
    bodies: list
    unit: str = "mm"

    def __getitem__(self, key):
        if isinstance(key, int):
            return self.bodies[key]
        for b in self.bodies:
            if b.name == key:
                return b
        raise KeyError(key)

    def __iter__(self):
        return iter(self.bodies)

    def __len__(self):
        return len(self.bodies)

    @property
    def bbox(self):
        lo = np.min([b.bbox[0] for b in self.bodies], axis=0)
        hi = np.max([b.bbox[1] for b in self.bodies], axis=0)
        return lo, hi

    def __repr__(self):
        rows = "\n  ".join(repr(b) for b in self.bodies)
        return f"Model(unit={self.unit!r}, {len(self.bodies)} bodies)\n  {rows}"

    def plot(self, **kw):
        """Plotly view of the input surfaces with detected feature edges."""
        from .plot import plot_model
        return plot_model(self, **kw)


@dataclass
class Mesh:
    """Tetrahedral mesh.

    points (n,3), tets (m,4) with positive orientation, region (m,) in 1..len(region_names)
    """
    points: np.ndarray
    tets: np.ndarray
    region: np.ndarray
    region_names: list
    unit: str = "mm"
    region_materials: list = None
    region_material_ids: list = None
    region_densities: list = None
    stats: dict = field(default_factory=dict)

    # ------------------------------------------------------------------ topology helpers
    def faces(self):
        """All tet faces with their owning tet: (faces (4m,3) sorted-vertex, tet index)."""
        T = self.tets
        F = np.concatenate([T[:, [1, 2, 3]], T[:, [0, 3, 2]], T[:, [0, 1, 3]], T[:, [0, 2, 1]]])
        owner = np.tile(np.arange(T.shape[0]), 4)
        return F, owner

    def boundary_faces(self, subset=None):
        """Faces of the tets in ``subset`` (bool mask or None = all) that are not shared
        with another tet of the subset, oriented outward.  Returns (faces, owning tet)."""
        T = self.tets
        idx = np.arange(T.shape[0]) if subset is None else np.flatnonzero(subset)
        Ts = T[idx]
        F = np.concatenate([Ts[:, [1, 2, 3]], Ts[:, [0, 3, 2]], Ts[:, [0, 1, 3]], Ts[:, [0, 2, 1]]])
        owner = np.tile(idx, 4)
        key = np.sort(F, axis=1)
        _, inv, cnt = np.unique(key, axis=0, return_inverse=True, return_counts=True)
        once = cnt[inv.ravel()] == 1
        return F[once], owner[once]

    def interface_faces(self):
        """Faces between different regions, or between a region and the outside.
        Returns (faces, region on one side, region on the other side (0 = outside))."""
        F, owner = self.faces()
        key = np.sort(F, axis=1)
        order = np.lexsort(key.T[::-1])
        ks = key[order]
        same = np.all(ks[1:] == ks[:-1], axis=1)
        pair_a = order[:-1][same]
        pair_b = order[1:][same]
        ra, rb = self.region[owner[pair_a]], self.region[owner[pair_b]]
        diff = ra != rb
        paired = np.zeros(F.shape[0], bool)
        paired[pair_a] = paired[pair_b] = True
        outer = ~paired
        faces = np.concatenate([F[pair_a[diff]], F[outer]])
        r1 = np.concatenate([ra[diff], self.region[owner[outer]]])
        r2 = np.concatenate([rb[diff], np.zeros(outer.sum(), np.int64)])
        return faces, r1, r2

    def check(self):
        """Validate the mesh.  Returns a dict; every count should be 0.

        inverted     tets with non-positive volume
        overshared   faces shared by more than two tets (broken connectivity)
        open_edges   edges used an odd number of times by a region's boundary faces
                     (that region's boundary would not be a closed surface)
        unused_nodes nodes not referenced by any tet
        """
        T = self.tets
        res = {"inverted": int(np.sum(self.volumes() <= 0))}
        F, owner = self.faces()
        key = np.sort(F, axis=1)
        _, cnt = np.unique(key, axis=0, return_counts=True)
        res["overshared"] = int(np.sum(cnt > 2))
        bf, r1, r2 = self.interface_faces()
        open_e = 0
        for r in range(1, len(self.region_names) + 1):     # each region must be closed
            f = bf[(r1 == r) | (r2 == r)]
            if f.size == 0:
                continue
            E = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
            _, ec = np.unique(E, axis=0, return_counts=True)
            open_e += int(np.sum(ec % 2 == 1))
        res["open_edges"] = open_e
        res["unused_nodes"] = int(self.points.shape[0] - np.unique(T).size)
        return res

    # ------------------------------------------------------------------ quality / reports
    def quality(self):
        from .quality import quality_table
        return quality_table(self)

    def volumes(self):
        P, T = self.points, self.tets
        a = P[T[:, 0]]
        v = np.einsum("ij,ij->i", P[T[:, 1]] - a, np.cross(P[T[:, 2]] - a, P[T[:, 3]] - a)) / 6
        return v

    def summary(self):
        from .quality import summary_text
        return summary_text(self)

    def __repr__(self):
        return (f"Mesh({self.points.shape[0]} nodes, {self.tets.shape[0]} tets, "
                f"{len(self.region_names)} regions, unit={self.unit!r})")

    # ------------------------------------------------------------------ output
    def plot(self, **kw):
        from .plot import plot_mesh
        return plot_mesh(self, **kw)

    def plot_quality(self, **kw):
        from .plot import plot_quality
        return plot_quality(self, **kw)

    def write_abaqus(self, path, unit="cm"):
        """Abaqus .inp for MCNP6 unstructured mesh (converted to cm by default)."""
        from .io import write_abaqus
        write_abaqus(path, self, unit=unit)

    def write_vtk(self, path):
        from .io import write_vtk
        write_vtk(path, self)

    def save(self, path):
        np.savez_compressed(path, points=self.points, tets=self.tets, region=self.region,
                            region_names=np.array(self.region_names), unit=self.unit)

    @classmethod
    def load(cls, path):
        d = np.load(path, allow_pickle=False)
        return cls(d["points"], d["tets"], d["region"], list(d["region_names"]), str(d["unit"]))
