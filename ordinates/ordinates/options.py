"""Every choice the solver and the cross-section collapse offer, with the hint a user
needs to pick one. A GUI can build its controls straight from ``OPTIONS``:

    OPTIONS[key] = {"label": ..., "hint": ..., "default": ..., "choices": [
        {"value": ..., "label": ..., "hint": ...}, ...]}       # or "type": "number"

``describe()`` prints them; ``defaults()`` returns {key: default}.
"""
from __future__ import annotations

OPTIONS = {
    "mode": {
        "label": "What to compute", "default": "cadis",
        "hint": "The same deterministic solve serves two purposes: answering the problem "
                "itself (forward), or steering the Monte Carlo run (adjoint).",
        "choices": [
            {"value": "forward", "label": "Forward: estimate the tallies",
             "hint": "Solves the problem as MCNP would and reports the same tallies per "
                     "source particle (cell, mesh, surface and point tallies with energy "
                     "bins and multipliers), in seconds to minutes and with no statistical "
                     "noise. Its error is discretisation instead: cell size, number of "
                     "directions, group structure. Use it to scope a problem, to check a "
                     "deck before a long run and to sanity-check MCNP's answers; refine "
                     "the mesh or the directions and compare to see how far to trust it."},
            {"value": "cadis", "label": "CADIS: weight windows for one tally",
             "hint": "An adjoint solve from the tally back to the source gives the "
                     "importance of every place and energy; weight windows and a biased "
                     "source follow from it. Every history is pushed towards that one "
                     "tally. The solve only steers MCNP, so a coarse one is enough: the "
                     "answer and its error bar still come from MCNP."},
            {"value": "fw_cadis", "label": "FW-CADIS: several tallies or a mesh tally",
             "hint": "A forward solve first, then an adjoint whose source is each tally's "
                     "response divided by its forward estimate: all the tallies (or every "
                     "cell of a mesh tally) converge at a similar rate. Costs two solves."},
            {"value": "phantom", "label": "Phantom: a body that could be anywhere",
             "hint": "Weight windows that converge what would get into a body (a vehicle, a "
                     "shield, a phantom with a target region and a response) wherever it "
                     "might be placed in a region of this problem, without modelling it "
                     "there. The body's own deck gives its response per unit fluence by "
                     "direction (one adjoint solve of the body alone, buildup and all); "
                     "averaged over orientations that is a response function of energy, "
                     "and FW-CADIS over every voxel of the region converges, in each, the "
                     "part of the spectrum that would reach the target. Assumes the body "
                     "would not change the field around it and that the field is uniform "
                     "over it (a body small against its distance to the sources and a mean "
                     "free path of what surrounds it: air, yes; water, no), and any "
                     "orientation. The map of its would-be response is an estimate within "
                     "those assumptions; the windows only steer MCNP."}]},
    "scheme_grid": {
        "label": "Cell scheme (grid)", "default": "sc",
        "hint": "How the flux varies inside a cell of a regular grid.",
        "choices": [
            {"value": "sc", "label": "Step characteristic",
             "hint": "Never negative and linear, so it works with every solver and "
                     "accelerator and always gives usable weight windows. The right choice "
                     "for variance reduction. First-order accurate: for forward answers, "
                     "cells of about one mean free path overestimate fluxes that have "
                     "streamed or leaked a long way by 5 - 10 %, halving with each halving "
                     "of the cell size."},
            {"value": "dd", "label": "Diamond difference",
             "hint": "Second-order accurate cell averages: on fine meshes the most "
                     "accurate cell, mesh and point tallies. Goes negative in cells more "
                     "than about two mean free paths thick, and its face fluxes (surface "
                     "tallies) are poor on coarse meshes. DSA with it needs a Krylov "
                     "solver."},
            {"value": "step", "label": "Step (upwind)",
             "hint": "Never negative, the most diffusive. A robust fallback."}]},
    "scheme_tets": {
        "label": "Cell scheme (tets)", "default": "ld",
        "hint": "How the flux varies inside a tetrahedron.",
        "choices": [
            {"value": "ld", "label": "Linear discontinuous",
             "hint": "Four unknowns per tet, second-order accurate. Can go negative in "
                     "tets many mean free paths thick."},
            {"value": "lumped", "label": "Lumped linear discontinuous",
             "hint": "The same with lumped matrices: fewer and smaller negative fluxes in "
                     "thick tets, slightly less accurate in thin ones."},
            {"value": "step", "label": "Step (upwind)",
             "hint": "One unknown per tet, never negative, first order: cheapest, most "
                     "diffusive."}]},
    "quadrature": {
        "label": "Directions", "default": "qr4x4",
        "hint": "The set of directions particles travel along. More directions cost "
                "proportionally more and reduce ray effects (streaks from small sources "
                "through voids or thin air).",
        "choices": [
            {"value": "qr", "label": "Octant range (n polar x n azimuthal per octant)",
             "hint": "Each octant integrated on its own: accurate where the flux jumps "
                     "across the coordinate planes, which is normal in shielding. The "
                     "default (4x4 = 128 directions); 2x2 is enough when scattering "
                     "dominates."},
            {"value": "lqn", "label": "Level symmetric S_N (N = 2 .. 16)",
             "hint": "The classic sets, the same from every axis. N(N+2) directions. "
                     "S8 is a common general choice."},
            {"value": "gc", "label": "Gauss-Chebyshev product",
             "hint": "Any number of polar and azimuthal angles; good when one axis is "
                     "special (ducts, slabs)."},
            {"value": "t", "label": "Triangular T_N",
             "hint": "N^2 directions per octant with positive weights at any N: use a "
                     "large N to fight ray effects."},
            {"value": "leb", "label": "Lebedev",
             "hint": "Integrates spherical harmonics exactly with the fewest directions: "
                     "efficient for smooth fluxes and high scattering orders."}]},
    "pn": {
        "label": "Scattering order", "type": "number", "default": 3,
        "hint": "Legendre order of anisotropic scattering kept. P3 for photons and for "
                "neutrons in light materials; P1 is usually enough for neutrons in heavy "
                "ones. The directions must be able to carry it (the solver says so if "
                "they cannot)."},
    "solver": {
        "label": "Scattering solver", "default": "gmres",
        "hint": "How the scattering within a group is converged. Every option reaches the "
                "same answer; they differ in the number of sweeps.",
        "choices": [
            {"value": "gmres", "label": "GMRES",
             "hint": "The default: robust, and the number of sweeps hardly grows as "
                     "scattering takes over. Keeps `restart` vectors in memory."},
            {"value": "bicgstab", "label": "BiCGSTAB",
             "hint": "Fixed, small memory (good for very large meshes); two sweeps per "
                     "iteration; convergence can be irregular."},
            {"value": "lgmres", "label": "LGMRES",
             "hint": "GMRES that carries information across restarts: helps when plain "
                     "GMRES stalls at each restart."},
            {"value": "gcrotmk", "label": "GCROT(m,k)",
             "hint": "Another restart-proof Krylov method; similar use to LGMRES."},
            {"value": "tfqmr", "label": "TFQMR",
             "hint": "Small memory like BiCGSTAB, smoother convergence, usually a few "
                     "more sweeps."},
            {"value": "si", "label": "Source iteration",
             "hint": "One sweep per iteration, no memory beyond the flux. Fine when "
                     "absorption or leakage dominate; slow, and it stops too early, when "
                     "scattering dominates, unless accelerated. Used automatically where a "
                     "sweep depends on the previous one (facing mirrors, cyclic meshes, "
                     "the diamond fixup)."}]},
    "accel": {
        "label": "Acceleration", "default": None,
        "hint": "A cheap low-order estimate of the error that sweeps remove slowly. With "
                "a Krylov solver it is the preconditioner; with source iteration it is "
                "added after each sweep.",
        "choices": [
            {"value": None, "label": "None",
             "hint": "Enough for most shielding problems with a Krylov solver."},
            {"value": "dsa", "label": "Diffusion synthetic (DSA)",
             "hint": "Best when scattering dominates and cells are a few mean free paths "
                     "or less (water, concrete, graphite): several times fewer sweeps. On "
                     "grids it is stable with source iteration for the step-characteristic "
                     "and step schemes; with diamond difference, and on tets (where the "
                     "diffusion operator is cell-centred and helps less), use it with a "
                     "Krylov solver. Weak across voids and strong material jumps."},
            {"value": "tsa", "label": "Transport synthetic (TSA)",
             "hint": "The error is estimated by a few S2 sweeps instead of diffusion: "
                     "works through voids and on tets where DSA struggles, at the price of "
                     "the extra low-order sweeps. `tsa_sweeps` (2) and `tsa_beta` (0: "
                     "the fraction of scattering dropped from the low-order problem) tune "
                     "it; raise beta towards 0.3 - 0.5 with source iteration when the "
                     "scattering ratio is close to 1."}]},
    "groups": {
        "label": "Coupled groups", "default": "gs",
        "hint": "How groups that feed each other from below (thermal upscatter, fission) "
                "are converged. Without such coupling the groups are simply solved from "
                "the top down, once.",
        "choices": [
            {"value": "gs", "label": "Gauss-Seidel",
             "hint": "Sweep the coupled groups in turn until they stop changing. Each "
                     "group converges to its own tolerance. Slow when upscatter is strong "
                     "unless two-grid is on."},
            {"value": "krylov", "label": "Krylov over all coupled groups",
             "hint": "One Krylov solve for all of them together: much faster than plain "
                     "Gauss-Seidel for strong upscatter or fission. Each group is scaled "
                     "by its own source so that weak groups converge too."}]},
    "two_grid": {
        "label": "Two-grid for upscatter", "type": "bool", "default": False,
        "hint": "With Gauss-Seidel: after each pass, one diffusion solve removes the "
                "slowest error, a fixed spectrum shape times a smooth function of "
                "position. Turns hundreds of passes into about ten in water or graphite."},
    "tol": {
        "label": "Tolerance", "type": "number", "default": 1e-5,
        "hint": "Relative residual. 1e-3 to 1e-4 is enough for weight windows of ordinary "
                "problems; use 1e-6 where the response is many decades below the source."},
    "fission": {
        "label": "Fission neutrons", "type": "bool", "default": True,
        "hint": "Follow the neutrons fission makes (subcritical multiplication). Turn off "
                "to treat fission as capture, as ADVANTG does: cheaper, and right when the "
                "source already includes them."},
    "first_collision": {
        "label": "First-collision source", "type": "bool", "default": True,
        "hint": "For point sources and point detectors: the uncollided flux is computed "
                "exactly along straight lines (near the point by tracing rays from it, so "
                "it is exact wherever the point sits), which removes ray effects. Grids "
                "only for now; on tets a point source is spread over its tet."},
    "self_shielding": {
        "label": "Resonance self-shielding", "default": "mixture",
        "hint": "How the dip of the flux inside resonances is accounted for when group "
                "cross sections are averaged.",
        "choices": [
            {"value": "none", "label": "None (infinite dilution)",
             "hint": "Every nuclide as if it were a trace: overestimates absorption in "
                     "resonance absorbers (U-238, tungsten, iron, lead...). Only for "
                     "comparisons."},
            {"value": "mixture", "label": "Mixture (narrow resonance)",
             "hint": "The flux inside each material is taken as the smooth spectrum "
                     "divided by that material's own total cross section, point by point, "
                     "so every nuclide is shielded by itself and by its neighbours. Right "
                     "for bulk materials; the default."},
            {"value": "lump", "label": "Lump (escape cross section)",
             "hint": "For pieces a few mean free paths across or smaller surrounded by "
                     "something else (fuel pins, wires, foils, source capsules): neutrons "
                     "arrive from outside, so the shielding is weaker. Give the mean chord "
                     "(4 x volume / surface) and, in a lattice, the Dancoff factor "
                     "(0 = alone, towards 1 = tightly packed)."}]},
    "thermal": {
        "label": "Thermal scattering", "default": "free_gas",
        "hint": "How neutrons scatter below a few eV, where the target atoms' motion "
                "matters and neutrons can gain energy.",
        "choices": [
            {"value": "rest", "label": "Targets at rest",
             "hint": "No upscatter: thermal neutrons pile up in the bottom group. Fastest "
                     "(no coupled-group iterations); acceptable when thermal neutrons do "
                     "not carry the response."},
            {"value": "free_gas", "label": "Free gas",
             "hint": "Atoms move as an ideal gas at the table's temperature: correct "
                     "thermal equilibrium and upscatter for any nuclide. The default."},
            {"value": "sab", "label": "S(alpha, beta) where given",
             "hint": "Bound-atom data (hydrogen in water or polyethylene, graphite, "
                     "beryllium...) from the thermal tables named for the material, free "
                     "gas for everything else. The most faithful thermal spectrum."}]},
    "extrapolate": {
        "label": "Extrapolate in cell size", "type": "bool", "default": False,
        "hint": "Forward mode on a grid: solve again with every cell halved and combine the "
                "two (Richardson). About nine times the work of one solve; removes most of "
                "the first-order error of the step-characteristic scheme and reports how "
                "large it was."},
    "ww_ratio": {
        "label": "Window ratio", "type": "number", "default": 5.0,
        "hint": "Upper bound / lower bound of each weight window. 5 is the usual value; "
                "smaller keeps weights tighter at the cost of more splitting."},
    "ww_bins": {
        "label": "Window energy bins", "type": "number", "default": None,
        "hint": "At most this many energy bins per particle in the .ww file (empty: one per "
                "group). Groups are merged where their importance is most alike, so the "
                "bins stay where it changes — e.g. where neutrons start to make photons "
                "that count (cadis.coarsen)."},
    "secondaries": {
        "label": "Secondary photons", "type": "bool", "default": True,
        "hint": "Coupled neutron-photon problems: where the response's photons are born "
                "(cells, materials, nuclide reactions, the parent neutron's energy), the share "
                "of the neutron importance that goes through photons, and PIKMT weights from "
                "it (secondary). Costs a forward solve (CADIS), and an adjoint solve without "
                "the photon part when the response has a neutron part too."},
}


# What changes with the mode. Forward answers are only as good as the discretisation, so
# its preset spends more on directions, tolerance and thermal physics; weight windows
# only steer, so the adjoint presets stay cheap.
PRESETS = {
    "forward": {
        "hint": "Finer directions and a tighter tolerance, bound-atom thermal scattering "
                "where tables are given, and Richardson extrapolation over two cell sizes "
                "(forward_extrapolated: the cell scheme is first order, so one solve with "
                "cells of a mean free path reads 5 - 15 % high; the extrapolated answer "
                "comes with its own error estimate and was within 3 % of Monte Carlo in "
                "the tests). Also use enough groups: about 40 or more for neutrons, with "
                "several thermal ones.",
        "settings": {"quadrature": "qr6x6", "pn": 3, "tol": 1e-6, "thermal": "sab",
                     "first_collision": True, "scheme_grid": "sc", "extrapolate": True}},
    "cadis": {
        "hint": "A coarse solve: the windows only need the importance to within a factor "
                "of a few. Drop to qr2x2 and P1 for a quick first set.",
        "settings": {"quadrature": "qr4x4", "pn": 3, "tol": 1e-4, "thermal": "free_gas",
                     "first_collision": True, "scheme_grid": "sc"}},
    "fw_cadis": {
        "hint": "As CADIS, for both of its solves.",
        "settings": {"quadrature": "qr4x4", "pn": 3, "tol": 1e-4, "thermal": "free_gas",
                     "first_collision": True, "scheme_grid": "sc"}},
    "phantom": {
        "hint": "As FW-CADIS for the problem's two solves; the body's own solve takes "
                "finer directions (its response function is read by direction).",
        "settings": {"quadrature": "qr4x4", "pn": 3, "tol": 1e-4, "thermal": "free_gas",
                     "first_collision": True, "scheme_grid": "sc"}},
}

# The forward mode's tallies and multipliers, for the same kind of control.
TALLIES = {
    "cell": {"mcnp": "F4", "label": "Cell flux",
             "hint": "Flux averaged over a set of cells (1/cm^2 per source particle)."},
    "mesh": {"mcnp": "FMESH", "label": "Mesh flux",
             "hint": "The flux in every cell of the solver's mesh, or averaged onto "
                     "another rectangular mesh."},
    "current": {"mcnp": "F1", "label": "Surface current",
                "hint": "Particles crossing a plane of the grid (or a rectangular window "
                        "of it), both directions counted; the two directions and the net "
                        "are reported too."},
    "surface": {"mcnp": "F2", "label": "Surface flux",
                "hint": "Flux averaged over a plane of the grid or a window of it."},
    "point": {"mcnp": "F5", "label": "Point detector",
              "hint": "Flux at a point, by adding up what every cell sends towards it along "
                      "straight lines (plus the direct flux of point sources): free of ray "
                      "effects at the detector. On tets it falls back to the flux of the "
                      "tet holding the point."},
}
RESPONSES = {
    None: {"label": "Flux", "hint": "No multiplier."},
    "total": {"label": "Collisions", "hint": "Flux x the material's total cross section."},
    "absorption": {"label": "Absorptions",
                   "hint": "Flux x the material's absorption cross section."},
    "nu-fission": {"label": "Fission neutrons",
                   "hint": "Flux x nu x the material's fission cross section."},
    "heating": {"label": "Heating (MeV/g)",
                "hint": "Energy deposited per gram, as F6: the tables' heating numbers. "
                        "Photon heating assumes the electrons stop where they are made."},
    "energy": {"label": "Energy deposited (MeV/cm^3)", "hint": "The same per unit volume."},
    "array": {"label": "Per-group values",
              "hint": "Any response function collapsed to the groups: a dose conversion "
                      "(DE/DF) with collapse.collapse_response, or a nuclide's reaction "
                      "(FM) with Library.response x its atom density."},
}


def defaults() -> dict:
    """Every option's default."""
    return {k: v["default"] for k, v in OPTIONS.items()}


def preset(mode: str) -> dict:
    """The defaults with the mode's own settings on top."""
    if mode not in PRESETS:
        raise ValueError(f"mode: one of {sorted(PRESETS)}")
    return {**defaults(), "mode": mode, **PRESETS[mode]["settings"]}


def describe(key: str = None) -> str:
    """The options (or one of them) as readable text."""
    out = []
    for k, o in OPTIONS.items():
        if key and k != key:
            continue
        out.append(f"{o['label']}  [{k}, default {o['default']!r}]\n    {o['hint']}")
        for c in o.get("choices", []):
            out.append(f"  - {c['label']} ({c['value']!r}): {c['hint']}")
    return "\n".join(out)
