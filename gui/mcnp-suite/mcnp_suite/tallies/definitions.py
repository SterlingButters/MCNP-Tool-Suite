r"""What each standard tally scores and the quantity it estimates: MCNP 6.3 manual
Table 2.2 (§2.5, "Tally Quantities Scored"), as Markdown with MathJax for the Tallies
tab's New tally section.

    definition(kind) -> Markdown        kind 1, 2, 4, 5, 6, 7, 8 or "mesh"

Scores are before the final normalization (per source particle unless WGT on SDEF says
otherwise, or by weight in KCODE). ψ(r, Ω, E, t) = v n(r, Ω, E, t) is the angular flux
(particles/cm²/sh/MeV/sr).
"""
from __future__ import annotations

_INT = r"\int\! dE \int\! dt"
_PSI = r"\psi(\vec r, \hat\Omega, E, t)"

# kind: (description, score, physical quantity, units, the symbols it uses)
TABLE = {
    1: ("surface current", r"W",
        rf"J = {_INT} \int\! dA \int\! d\Omega \; \hat\Omega\cdot\hat n \; {_PSI}",
        "particles", ["W", "n", "J"]),
    2: ("surface fluence", r"\dfrac{W}{|\mu| A}",
        rf"\phi_S = \dfrac{{1}}{{A}} {_INT} \int\! dA \int\! d\Omega \; {_PSI}",
        "particles/cm²", ["W", "mu", "A"]),
    4: ("cell fluence", r"\dfrac{W\, T_l}{V}",
        rf"\phi_V = \dfrac{{1}}{{V}} {_INT} \int\! dV \int\! d\Omega \; {_PSI}",
        "particles/cm²", ["W", "Tl", "V"]),
    5: ("detector fluence", r"\dfrac{W\, p(\hat\Omega_P)\, e^{-\lambda}}{L^2}",
        r"\phi_P = \int\! dE \int\! dt \int\! d\Omega \; \psi(\vec r_P, \hat\Omega, E, t)",
        "particles/cm²", ["W", "p", "lambda", "L"]),
    6: ("energy deposition", r"W\, T_l\, \sigma_t(E)\, H(E)\, \dfrac{\rho_a}{m}",
        rf"H_t = \dfrac{{\rho_a}}{{m}} {_INT} \int\! dV \int\! d\Omega \; \sigma_t(E)\, H(E)\, {_PSI}",
        "MeV/g", ["W", "Tl", "sigt", "H", "rhoa", "m"]),
    7: ("fission-energy deposition", r"W\, T_l\, \sigma_f(E)\, Q\, \dfrac{\rho_a}{m}",
        rf"H_f = \dfrac{{\rho_a Q}}{{m}} {_INT} \int\! dV \int\! d\Omega \; \sigma_f(E)\, {_PSI}",
        "MeV/g", ["W", "Tl", "sigf", "Q", "rhoa", "m"]),
    8: ("pulse-height tally", r"W_C \text{ put in bin } E_D", r"\text{pulses}", "pulses",
        ["WC", "ED"]),
}

SYMBOLS = {
    "W": r"$W$: the particle's weight",
    "WC": r"$W_C$: the collective weight of a history (§2.5.5)",
    "n": r"$\hat n$: the surface normal ($\mu = \hat\Omega\cdot\hat n$); $J$ is the total "
         r"current crossing the surface, $J_+ + J_-$, not the net current",
    "J": "",
    "mu": r"$\mu = \hat\Omega\cdot\hat n$: the cosine between the track and the surface "
          r"normal",
    "A": r"$A$: the surface's area (cm²), from MCNP or the SD card",
    "V": r"$V$: the cell's volume (cm³), from MCNP or the VOL / SD card",
    "Tl": r"$T_l$: the track length in the cell (cm)",
    "p": r"$p(\hat\Omega_P)$: the probability density of scattering (or starting) towards "
         r"the detector point",
    "lambda": r"$\lambda$: the mean free paths from the event to the detector",
    "L": r"$L$: the distance from the event to the detector (cm)",
    "sigt": r"$\sigma_t(E)$: the microscopic total cross section (b)",
    "sigf": r"$\sigma_f(E)$: the microscopic fission cross section (b)",
    "H": r"$H(E)$: the heating number (MeV per collision)",
    "Q": r"$Q$: the prompt energy released per fission (MeV)",
    "rhoa": r"$\rho_a$: the atom density (atoms/b·cm)",
    "m": r"$m$: the cell's mass (g)",
    "ED": r"$E_D$: the energy a history deposits in the detector (MeV)",
}


def definition(kind) -> str:
    """Markdown (MathJax) for tally ``kind``: what it scores and what that estimates."""
    if kind == "mesh":
        return ("**FMESH** · track-length fluence in each mesh voxel (as F4, per voxel)\n\n"
                r"Score $\dfrac{W\, T_l}{V_\text{voxel}}$ · estimates "
                r"$\phi_V = \dfrac{1}{V} \int\! dE \int\! dt \int\! dV \int\! d\Omega"
                r"\; \psi(\vec r, \hat\Omega, E, t)$ over the voxel · particles/cm²")
    try:
        desc, score, phys, units, syms = TABLE[int(kind)]
    except (KeyError, TypeError, ValueError):
        return ""
    lines = [f"**F{int(kind)}** · {desc} · {units} (manual Table 2.2)",
             "",
             f"Score per event: ${score}$",
             "",
             f"$${phys}$$"]
    where = [SYMBOLS[s] for s in syms if SYMBOLS.get(s)]
    if where:
        lines += ["", "Where " + "; ".join(where) + "."]
    return "\n".join(lines)
