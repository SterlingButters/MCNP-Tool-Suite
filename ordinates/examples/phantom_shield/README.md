# Phantom shields: validation

Checks of `docs/math.md` §17 (the response behind a shield that is not in the model, and
FW-CADIS on it). Synthetic 4-group data (`xsdata.py`), a 10 cm steel-like template, a
dose-like response behind it. The Monte Carlo codes here (`mcslab.py`, `mc3d.py`) are
independent of the S_N sweeps; `slab1d.py` is a separate 1-D S_N for the transfer function.

| script | what it checks | time (2 cores) |
|---|---|---|
| `check1_transfer.py` | T(E, μ): exact without scattering, vs a slab Monte Carlo, the orientation average, ordinates' own sweeps | 1 min |
| `check2_real_shields.py [NU NS]` | phantom vs a real 40 × 40 / wide / edge-on shield in a 3-D room | 1–5 min |
| `check2_uniform_field.py [NH]` | the same in a laterally uniform field (mirrors): exact but for reflection | 1 min |
| `check2_spreading_and_ranking.py [NU NS d flat]` | centre vs whole face; which incident group and angle carries the response | 3–6 min |
| `check3_biasing.py [seconds] [concrete\|wet]` | analog vs flux FW-CADIS vs phantom FW-CADIS at equal time | 4 min at 60 s |

Run from anywhere with the venv that has numba and scipy, e.g.
`python check3_biasing.py 60 wet`. Results are in `docs/math.md` §17.

Two geometries (`docs/math.md` §17.1): a vehicle's response function from one adjoint
S_N solve, and the S_N free field it is folded with.

| script | what it checks | time (2 cores) |
|---|---|---|
| `check4_vehicle.py [nper]` | A(E, Ω) per direction and folded with free fields, vs Monte Carlo plane waves; plain vs first-collision split | 4 min |
| `check5_freefield.py [nper]` | the S_N free field (rays rebuilt from the emission density) folded with A, vs Monte Carlo | 3 min |

`vehicle.py` (the vehicle, its S_N response function and its Monte Carlo) and
`freefield.py` (the thin medium, the ray rebuild, the Monte Carlo fold) hold the pieces.
