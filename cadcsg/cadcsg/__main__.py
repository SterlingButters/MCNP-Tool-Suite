"""Command line: CAD -> MCNP deck, or MCNP deck -> STEP (picked from the input's extension)."""
from __future__ import annotations

import argparse
import fnmatch  # noqa: F401  (documented pattern syntax for --mat)
import os
import sys
import time

CAD_EXT = (".step", ".stp", ".brep", ".brp")


def _materials(specs):
    out = {}
    for s in specs or ():
        pat, _, rest = s.partition("=")
        m, _, rho = rest.partition(",")
        out[pat] = (int(m), float(rho) if rho else -1.0)
    return out


def main(argv=None) -> int:
    """``python -m cadcsg file``: STEP / BREP to an MCNP deck, or a deck to STEP."""
    ap = argparse.ArgumentParser(prog="python -m cadcsg", description=__doc__)
    ap.add_argument("input", help="STEP / BREP file (-> MCNP) or MCNP deck (-> STEP)")
    ap.add_argument("-o", "--output", help="output file (default: input name with .i or .step)")
    ap.add_argument("--scale", type=float, default=None,
                    help="CAD length unit in cm (default 0.1: STEP files are read in mm)")
    ap.add_argument("--mat", action="append", metavar="GLOB=M[,RHO]",
                    help="material for solids whose name matches GLOB, e.g. 'steel*=3,-7.9' "
                         "(repeat; first match wins)")
    ap.add_argument("--world", type=float, nargs=6, metavar=("X0", "X1", "Y0", "Y1", "Z0", "Z1"),
                    help="world box in cm (CAD -> MCNP) or clipping box (MCNP -> CAD)")
    ap.add_argument("--no-macrobodies", action="store_true", help="CAD -> MCNP: plain surfaces only")
    ap.add_argument("--particles", default="n", help="IMP particle list, e.g. n,p (default n)")
    ap.add_argument("--verify", type=int, default=None, help="check points per cell (0 = no check)")
    ap.add_argument("--title", default="", help="deck title")
    ap.add_argument("--no-void", action="store_true", help="MCNP -> CAD: leave out void cells")
    a = ap.parse_args(argv)

    from . import CadOptions, Options, cad_to_csg, csg_to_cad
    t0 = time.time()
    stem, ext = os.path.splitext(a.input)
    if ext.lower() in CAD_EXT:
        out = a.output or stem + ".i"
        opts = Options(world=a.world, materials=_materials(a.mat), particles=a.particles,
                       title=a.title or f"{os.path.basename(a.input)} (cadcsg)",
                       macrobodies=not a.no_macrobodies)
        if a.verify is not None:
            opts.verify = a.verify
        conv = cad_to_csg(a.input, out=out, options=opts,
                          scale=a.scale if a.scale is not None else 0.1)
        n_ok = sum(1 for s in conv.solids if s.expr is not None)
        print(f"{n_ok}/{len(conv.solids)} solids -> {out} ({time.time() - t0:.1f} s)")
        if conv.report:
            r = conv.report
            print(f"check: worst cell mismatch {r['worst_cell_mismatch']:.2e}, "
                  f"{r['gaps']} gap and {r['overlaps']} overlap points of {r['world_points']}")
        for w in conv.warnings:
            print("warning:", w)
        return 0 if n_ok == len(conv.solids) else 1
    out = a.output or stem + ".step"
    opts = CadOptions(bounds=a.world, include_void=not a.no_void)
    if a.verify is not None:
        opts.verify = a.verify
    res = csg_to_cad(a.input, out=out, options=opts)
    print(f"{len(res.solids)} solids -> {out} ({time.time() - t0:.1f} s)")
    if res.report:
        r = res.report
        print(f"check: {r['mismatch']} model and {r['cell_mismatch']} cell mismatches "
              f"at {r['points']} points")
    for w in res.warnings:
        print("warning:", w)
    return 0


if __name__ == "__main__":
    sys.exit(main())
