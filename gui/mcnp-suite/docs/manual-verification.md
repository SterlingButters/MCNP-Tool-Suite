# Checked against the MCNP 6.3.2 manual

Source: *MCNP 6.3.2 Theory & User Manual*, LA-UR-26-23119 Rev. 1. Page numbers are the
manual's printed page numbers (PDF page − 4). Every rule below has a test in `tests/`
(`test_tallycheck.py`, `test_ident.py`, `test_nucdata.py`, `test_deck.py`).

## Fixed: the code disagreed with the manual

| Area | Before | Manual | Now |
|---|---|---|---|
| FM on F8 | warning, "confirm" | "Disallowed for tally type 8" (§5.9.7, p. 478) | error; Apply refuses |
| FM on F6/F7 | warning, "rarely intended" | "only the multiplicative constant can be specified" (§5.9.7, p. 478) | error unless the FM is a constant |
| FM grammar | first-order parse: one product or one sum, `T` only | bin sets → multiplier sets → reaction lists; special set `c k`; attenuator `c -1 m px …`; `:` adds, `#` subtracts, multiply first; one bin per reaction list; `T` and `C` flags (§5.9.7, pp. 477–479; Example 1 Cases 1–3, p. 481–482) | full grammar; each bin's units computed; unlike sums are errors |
| Special multipliers | not recognised (`1 -2` read as material −2) | k = −1 1/weight, −2 1/velocity, −3 σ of first interaction (p. 478; Example 6, p. 483) | supported; 1/velocity carries sh/cm; k = −3 on electrons is an error |
| m = 0 | accepted | "May be set to 0 for FMESH tallies" only (p. 478) | error on F tallies |
| Neutron −1, −3 | "total", "elastic" | "without thermal" (Table 5.19, p. 479) | wording fixed |
| Missing R numbers | neutron −1…−8 only; photon positive R unknown; proton 1–4 | neutron −9 (ν delayed); photon positive R = photonuclear 1–4, > 4 (18 = (γ,f)); proton ±1…±4; electron 1–13 (Table 5.19, pp. 479–480; note 2, p. 480; Example 3, p. 483) | catalogue extended |
| Positive R not in the list | warning "not a reaction number" | yields 1000·k + R and photon-production MT·1000 + i are looked up in the table (pp. 480–481) | info "looked up in the table"; the MTR check still runs for neutrons |
| Built-in neutron heating | `-1 -4` | "you must enter -4 1 for neutron heating" (Example 5, p. 483) | `-4 1` |
| MT availability | assumed MT 1, 2 **and 101** in every neutron table | "MT=1 and MT=2, are adjusted for temperature … All other reactions are interpolated directly from the library data tables" (p. 481) | only MT 1 and 2 assumed; 101 must be in the table's MTR (use R = −2 for absorption) |
| Cosine total bin | `NT` written when no total wanted; nothing otherwise | C has no automatic total; `T` asks for one (§5.9.5, p. 475). E/T add one unless `NT` (pp. 472–474) | `C… T` when total is on; `NT` only on E/T |
| Cosine bins on F2 | accepted silently | "the code prints a warning when a Cn is used with an F2 tally" (p. 475) | warning |
| Energy bound 0 | refused | E8 should start with a zero bin and an epsilon bin, `E8 0 1E-5 …` (§5.9.1, pulse-height tallies, p. 464) | 0 allowed; F8 without them gets an info note |
| DE/DF on F8 | warning, "confirm" | no such restriction (§5.9.8) | removed |
| DE0/DF0 | ignored | n = 0 applies to every tally without its own (p. 485) | read; shown as "name · DE0" |
| DFn IC=… | not read | built-in responses via keywords on DF, no DE (pp. 484–485) | read; IC=99 gives Sv/h (IU=2, default) or rem/h (IU=1) |
| LIN/LOG on DE/DF | dropped on upload, never written | per card, default LOG (p. 485) | kept with the response and written back |
| Response outside its table | not stated | "use either the highest or the lowest value" (p. 485) | info note with the table's range |
| F7 particles | any | "Tally type 7 allows P = n only" (p. 455) | error otherwise |
| Tally names | "flux" | Table 5.18 says fluence (per second only if the source is) (p. 454) | "fluence" |
| *F × response | always warned | n/a (unit logic) | warns for per-fluence factors (pSv·cm²); *F × μen/ρ (cm²/g) recognised as dose |
| Line length | warning over 80, error over 128 | 128 columns after tabs expand to stops every 8; unprintable/non-ASCII read as blanks (§3.2.2, p. 242) | 128 after tab expansion; non-ASCII warning says MCNP blanks it |
| Repeat shorthand | `R`, `I`, `LOG` without n not counted | n is assumed to be 1 (§4.4.5, p. 267) | counted as 1 |
| Avogadro, neutron mass | NIST values | MCNP uses 0.59703109 ×10²⁴ per neutron mass and 1.008664967 u (§4.1, p. 262) | MCNP's constants |
| Target identifiers | integer ZAIDs only | ZAID, SZAID and names (`H-1`, `U238`, `Tc-99m1`); Am-242 / Am-242m1 swap (§1.2.2, pp. 35–36, Table 1.1) | all three forms, one internal key; labels like "Ag-110m1" |
| Table identifiers | `92238.80c` only | also string libraries `U-238.Lib80x-293.6K.c` (§1.2.3, p. 36; Table B.1) | both |
| Library priority | suffix → M keyword → M0 → first in xsdir | 1 MX full table id, 2 M-card full id, 3 xLIB on M, 4 xLIB on M0 (§5.6.1, p. 323); otherwise first match in xsdir (§2.3.1, p. 63) | MX added (full id, target substitution, `MODEL`); xLIB values may omit the period/physics letter |
| Missing table | natural elements silently broken out, implying MCNP does the same | "If a dataset is not found, the code will report an error" (§2.3.1, p. 63) | the breakout is labelled reference-only; hint says MCNP stops |
| xsdir | `DATAPATH` anywhere; '=' required; fixed default name | first line, columns 1–5, '=' optional; data search order; `xsdir_mcnp6.3` default (App. B; Table 3.4) | as the manual |
| XS / AWTAB cards | ignored | XS adds directory entries; AWTAB overrides atomic weights (§5.6.8–5.6.9, p. 334) | both used when resolving tables and number densities |

## Confirmed: no change needed

| Claim in the code | Manual |
|---|---|
| Base units F1 particles, F2/F4/F5 1/cm², F6/F7 MeV/g, F8 pulses; *F → MeV, jerks/g; +F8 charge | Table 5.18, p. 454 |
| `*` multiplies scores by energy; no `*` with `+` | p. 454 |
| Negative c → \|c\| × atom density, type 4 only | §5.9.7 note 2, p. 479 |
| `16:17` sums reactions; R = −2 is capture (n,0n) | Example 6, pp. 483–484 |
| `FM4 -1 m -6 -7` is the track-length k estimate (built-in "Fission neutron production") | Example 4, p. 483 |
| Reaction cross sections are microscopic (b) | note 4, p. 479 |
| DE/DF default LOG–LOG; equal entry counts; DE increasing | p. 485 |
| E/T bounds ascending; C bounds c₁ > −1, last = 1; C on F1/F2 only | pp. 472–475 |
| Comments: `c` in columns 1–5 then a blank; `$` ends data on a line | pp. 242, 266 |
| MCNP stops reading at the blank-line terminator; what follows is free for documentation (where the study block lives) | §4.2, p. 263 |
| Time in shakes (10⁻⁸ s) | §4.1, p. 262 |
| First matching xsdir entry wins; photoatomic/electron data looked up with A = S = 0 | §2.3.1, p. 63 |
| Elemental atom densities use the xsdir elemental mass | §5.6.1, p. 323 |
| LIKE n BUT | p. 276 |
| MCTAL layout read by `outputs.py` | §6.3.4, p. 660 |

## Not settled by the manual

- **Several multiplier sets in one bin set**, e.g. `((c1 m1 R1) (c2 m2 R2))`: the manual says an attenuator in the set
  "is applied to every bin created by the multiplier sets" (p. 479). The code reads that as one bin per multiplier set.
- **Electron R units**: Table 5.19 gives none. The code uses MeV·cm²/g for stopping powers and g/cm² for range; the rest
  show "?".
- **IC= detector responses** (Table 5.21): read, but their units aren't tracked.
- **MT 180** symbol comes from OpenMC, not the manual (which defers to ENDF-6).
- The writer still wraps cards at 80 columns. That's a style choice, not an MCNP rule.
