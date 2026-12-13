"""The texts of `ui.help` (see there). Plain text; a blank line starts a paragraph.
Manual references are to the MCNP 6.3 manual (LA-UR-22-30006 / 6.3.2) by section."""
# flake8: noqa: E501  (prose)

# =============================================================================== sections
SECTIONS = {
    # ---------------------------------------------------------------- Geometry
    "Load geometry":
        "Bring geometry in from outside.\n\n"
        "An MCNP deck: its cell and surface cards replace the editor's (data cards stay).\n"
        "A CAD file: STEP / BREP are exact solids; 3MF / STL / OBJ are triangles. The parts "
        "are shown in the plotter first; give each a material and density, then convert "
        "them into MCNP cells (cadcsg) or mesh them for an unstructured-mesh universe "
        "(tetforge, EMBED, manual §5.5.6).",
    "rg-section":
        "Repeated structures (manual §5.5.5): a universe (U=) is a set of cells that is "
        "placed inside another cell with FILL=. A lattice (LAT=1 square / hexahedral, "
        "LAT=2 hexagonal prism) is a cell whose one element repeats forever in its "
        "universe; FILL=… with index ranges says which universe sits in each element.\n\n"
        "Here: a pin = concentric cylinders about z (a universe); a lattice = a LAT cell "
        "filled element by element (pick elements on the board, Fill); a core = a lattice of "
        "lattices; axial zones = a unit cut by pz planes, each zone its own copy (at its "
        "own temperature if given). Geometry only: regions are written void and given "
        "their materials in Materials › Cell assignments. Every change is written into the "
        "deck at once, and everything is read back from the deck, so hand-written "
        "universes appear here too.",
    "tr-section":
        "Coordinate transformations (TR, §5.5.3; TRCL, §5.5.4).\n\n"
        "A TRn card defines a displacement and a rotation. Surfaces use it (surface card "
        "'s n type …': the surface is written in the moved frame), cells use it (TRCL=n, "
        "or the transformation inline on the cell as TRCL=(…)), and so do fills "
        "(FILL=u (n)).\n\n"
        "A cell with TRCL is the cell its card describes, rotated and then moved: MCNP "
        "makes moved copies of its surfaces, numbered 1000·cell + surface. The nine "
        "rotation entries are the cosines between the moved axes and the global ones "
        "(with *, the angles in degrees).",
    "vol-section":
        "Cell volumes (VOL, §5.5.6) and surface areas (AREA, §5.5.7).\n\n"
        "MCNP divides cell tallies (F4, F6, F7) by the cell's volume and surface-flux "
        "tallies (F2) by the area. It computes them itself for cells bounded by planes, "
        "spheres, cylinders and cones about an axis, and for many unions of those; for "
        "anything else (tori, general quadrics, lattices) it cannot, and says so — the "
        "tally then needs VOL / AREA or SD. A wrong VOL silently scales the tally, which "
        "is why an independent estimate is shown beside it.",
    "chk-section":
        "Where the geometry is wrong: a point in two cells (an overlap) or in none (a gap). "
        "MCNP finds these only when a particle happens to get lost there, and then stops "
        "after 10 lost particles (LOST card). Here straight lines cross the whole geometry "
        "the way particles do, through fills, lattices and transformations; every piece "
        "of line between two surfaces of the cells around it is classified by counting "
        "the cells that claim it, universe by universe, so any overlap or gap a line "
        "crosses is found, however thin. The lines are uniformly random, so the length of "
        "line inside a problem estimates its volume (4 V / S per line, S the area of the "
        "box checked). What no line crosses is not found by them, so meanwhile the full "
        "check runs in the background: it covers all of space, box by box, without lines "
        "or points — a box is fine, a gap or an overlap once every surface's side is known "
        "over all of it (or every way its few undecided surfaces can go gives the same "
        "answer), and is split while it could still hold a problem not confirmed yet. When "
        "it is done its findings join the list: it says what the lines missed (or that "
        "they missed nothing), and its volumes replace the lines' estimates. Spots it "
        "can't settle (where surfaces touch, or many meet, down to two millionths of the "
        "model's size) are counted and said. In the plotter the cells turn see-through "
        "and each problem shows as "
        "its shape (a translucent shell, from points on a grid around where the lines "
        "found it, classified the same way) where it is thick enough for the grid, and "
        "always as the pieces of line in it with a cross at each.",
    "hl-section":
        "Mark a part of space in the plotter and measure it. A region is written as MCNP "
        "writes geometry: a macrobody (RPP, BOX, SPH, RCC, RHP / HEX, REC, TRC, ELL, WED, "
        "ARB: the inside of it), or a cell's geometry over the deck's own surfaces and "
        "cells (intersections, : unions, parentheses, #n complements). It is a shape in "
        "the real world: the surfaces are taken as written, not through any fill. The "
        "cells turn see-through while regions are drawn; the volume is the region's "
        "inside the deck's bounds, from the drawn shape (good to a fraction of a percent "
        "for a few-cm region in a metre-size model).",
    "bc-section":
        "Boundary conditions (§5.3). By default a particle leaving the problem into a "
        "zero-importance cell is killed (vacuum). A surface can instead:\n"
        "• reflect it specularly (*n on the surface card): a mirror plane of symmetry;\n"
        "• send it back isotropically, cosine-distributed (+n): a white boundary, e.g. "
        "an infinite lattice cell's outer surface;\n"
        "• carry it to its partner plane (n −k): periodic, for infinite repetition.\n\n"
        "Reflecting boundaries spoil point detectors and DXTRAN (their contributions don't "
        "see the mirrored geometry), so MCNP warns.",
    "ref-section":
        "Find where a cell or surface number is used — cell cards (geometry, #n "
        "complements, LIKE n BUT), tallies (including < chains), CF / SF / FS / FU, "
        "SDEF CEL and SUR, SSW / SSR, PTRAC and more — and renumber it everywhere at once, "
        "so nothing is left pointing at the old number.",
    # ---------------------------------------------------------------- Materials
    "Material library":
        "Materials to put into the deck: the PNNL-15870 Rev. 2 compendium (411 "
        "materials, compositions and densities) plus the ones you make. The M card shown "
        "is what Add writes: weight fractions are negative on an M card, atom fractions "
        "positive (§5.6.1).",
    "Materials in the deck":
        "The deck's M cards. An M card lists nuclides (ZAID) and their fractions; the "
        "density is not on it — each cell gives its own (negative: g/cm³, positive: "
        "atoms/b·cm), so one material can be used at several densities.\n\n"
        "Pick one to see its nuclides, which table each will load (the suffix decides "
        "the evaluation and temperature) and its S(α,β) tables (MT card).",
    "ca-section":
        "Which material and density each cell has. The second and third entries of a "
        "cell card: m and ρ (ρ < 0: g/cm³; ρ > 0: atoms per barn·cm; m = 0: void, no "
        "density). Filter in the table's header row, tick, assign the material picked above.",
    "burn-section":
        "Depletion (BURN, §5.8.14): MCNP runs KCODE criticality steps, and between "
        "them CINDER90 depletes and activates the burned materials with the fluxes and "
        "reaction rates just tallied (predictor-corrector). Needs CINDER.dat with the "
        "data.\n\n"
        "TIME (days per step) with PFRAC (fraction of POWER during the step) set the "
        "power history; MAT lists the materials (negative: counted for the power but "
        "not transmuted); MATVOL gives their total volumes when MCNP can't compute them "
        "(repeated structures!). Results go to the OUTP burnup tables.\n\n"
        "Activation (ACT, §5.7.3): delayed particles — neutrons, gammas, betas, positrons, "
        "alphas — from the radioactive nuclides the transport makes, fission products "
        "(FISSION) and activation products (NONFISS); the delayed-neutron and gamma data "
        "(DN, DG), how many lines are kept (THRESH), delayed-neutron biasing (DNBIAS), "
        "energy biasing (DNEB, DGEB), cutoffs (PECUT, HLCUT), NAP and SAMPLE.",
    "da-chart-section":
        "The chart of nuclides (Z up, N across): every nuclide with ENDF/B-VIII.0 decay data, "
        "the stable ones and, past roentgenium, AME2020's. New material: a click adds the "
        "nuclide to the material. Deck cells: the picked cells' nuclides are outlined. The "
        "ticked constituents are filled, and shown in the plotter's views (cross sections, "
        "decay, reactions, excited states, isomer branching, fission yields).",
    "da-constituents":
        "New material: the nuclides of the material being built and their fractions, added "
        "to the material library at the bottom. Deck cells: the picked cells' materials, "
        "nuclide by nuclide (read only; each cell's rows together). Tick rows to show those "
        "nuclides in the plotter.",
    # ---------------------------------------------------------------- Source
    "dl-section":
        "Source distributions (§5.8.2–5.8.5). SDEF variables can be distributions: "
        "ERG=d1 means 'sample the energy from distribution 1'.\n"
        "SIn: the values (bins H, points of a density A, discrete values L);\n"
        "SPn: their probabilities (or −k: a built-in function, e.g. −3 Watt fission);\n"
        "SBn: a biased version, sampled instead, with the weight corrected so the "
        "answer stays unbiased.\n"
        "Recipes saved here can be written into any deck.",
    # ---------------------------------------------------------------- Bateman
    "dk-section":
        "What you start with at time 0: a library material (made from the chart of nuclides "
        "in the Data tab: New material ›), as a mass or an activity, or a cell's material "
        "(its M card and density × its VOL). The sample's mass is shown whatever it is.",
    "bt-time":
        "The inventory is decayed from 0 to the end (Bateman equations over the ENDF/B-VIII.0 "
        "chains, solved with CRAM-48: daughters grow in). Everything below is shown at At, "
        "any time from 0 to the end, solved there exactly; what you keep (a decay source, "
        "a material) is the inventory at At.",
    "bt-over":
        "Activity, atoms or mass of the largest nuclides (and the total) from just after 0 "
        "to the end, log-log. The dashed line is At.",
    "bt-flows":
        "A Sankey of every decay from 0 to At: each link is the number of atoms that went "
        "from one nuclide to the next (branchings split them). Starting nuclides blue, "
        "radioactive ones red, stable ones green.",
    "bt-emissions":
        "What the inventory at At emits per second: photons (γ, x-rays), β⁻ / β⁺ and "
        "conversion / Auger electrons, alphas and spontaneous-fission neutrons, with each "
        "particle's spectrum as it would be written (lines exactly, or binned on an energy "
        "binning).",
    "bt-top-section":
        "Which nuclides emit a particle in an energy window at At, largest first, and the "
        "starting nuclides their atoms came from (exact: every starting nuclide's atoms are "
        "followed on their own).",
    "bt-dep":
        "Depletion and activation of the deck's own materials under its source. A plan "
        "first: S_N solves (the Deterministic Solve tab's mesh and groups) find the times to "
        "rerun MCNP — each step is a predictor (rates held at the step's start, as an MCNP "
        "step does) checked against a corrector (start and end rates averaged); a step whose "
        "predictor errs by more than 5 % on a nuclide that matters (≥ 0.1 % of its cell's "
        "interaction rate or activity) is redone shorter, and the next is sized from the "
        "error. Then MCNP step by step: each step's deck holds each cell's material (its own "
        "M card) and an F4 per cell with FM bins for every nuclide's transmuting reactions "
        "(MCNP's own continuous-energy rates); after the run, Bateman carries the materials "
        "over the step with those rates and writes the next deck. Nuclides without a "
        "transport table stay in the inventory (saved beside the deck as .depletion.json). "
        "The history mixes irradiation (at a level) and cooling; a KCODE deck is held at a "
        "fission power. Capture and (n,2n) to an isomer branch by the step's spectrum "
        "(ENDF/B-VIII.0 MF9/MF10). A lattice's elements (a core's assemblies) are grouped "
        "into zones by their S_N rates; a cell placed several times otherwise depletes as "
        "the average of its placements.",
    "bt-keep":
        "Keep what is there at At: as a decay source in the distribution library (its "
        "PAR / ERG spectra, WGT = the total rate if ticked; Source › Distributions › Add to "
        "Deck writes it to the SDEF), or as a material in the material library (its "
        "composition then, natural elements of a library material kept as they were).",
    "ss-section":
        "An arbitrary source file (RSSA) that MCNP reads with SSR (§5.8.9), sampled from "
        "variables you define — for sources SDEF can't express. Each variable is "
        "independent (sampled from discrete values with probabilities, or from a PDF you "
        "write between two limits, divided by its integral) or dependent (an equation of "
        "other variables). x y z, u v w, E, t and wgt make the particle; any others are "
        "yours to build them from (a radius and two angles make a sphere, …).\n\n"
        "Every sampled variable is drawn by inverting its CDF with one uniform number, from "
        "the generator you pick (pseudo-random, Sobol', Halton, Latin hypercube or your own "
        "function).\n\n"
        "The file holds particles crossing a surface; here they are written on a dummy "
        "surface and SSR's TR (Detail 5), so each particle starts where it was sampled "
        "and MCNP finds its cell.",
    # ---------------------------------------------------------------- Tallies
    "New tally":
        "Tallies (§5.9) are what MCNP measures:\n"
        "F1 current across a surface (particles);\n"
        "F2 flux averaged over a surface (particles/cm²);\n"
        "F4 flux averaged over a cell (particles/cm², track length / volume);\n"
        "F5 flux at a point detector (next-event estimator);\n"
        "F6 energy deposition (MeV/g), F7 fission energy deposition (MeV/g);\n"
        "F8 pulse height (counts per energy deposited per history);\n"
        "FMESH flux on a mesh superimposed on the geometry.\n"
        "All are normalised per source particle. Tally numbers end in the type digit "
        "(F14, F24 are F4s).",
    "tally-section":
        "Every tally of the deck: what it tallies, its units and (FMESH) its TR. The "
        "Units column follows from everything applied to it: e.g. F4 × DE/DF in pSv·cm² "
        "gives pSv per source particle. Edit Cells / surfaces to change the bins; bins, "
        "multipliers, attenuators, special treatments, the other modifier cards and "
        "responses are applied in the tables below (their items are defined in "
        "Modifiers and Responses), FQ / TF in Reports.",
    "ta-binning-section": "E / T / C bins of each tally (FMESH: EMESH / TMESH), from the "
                          "binnings defined in Modifiers.",
    "ta-multiplier-section": "FM reaction multipliers (constant × reactions of a material) "
                             "and EM / TM / CM values per bin, defined in Modifiers.",
    "ta-attenuator-section": "Thin-layer attenuation on the tally's FM card (kept together "
                             "with its multiplier), defined in Modifiers.",
    "ta-special-section": "FT special treatments (and FU for those that bin by something): "
                          "one named configuration per tally, defined in Modifiers.",
    "ta-other-section": "FS segments, SD segment divisors, SF surface flags and CF cell "
                        "flags, typed per tally and checked against it.",
    "ta-response-section": "DE / DF response functions (dose, detector), defined in "
                           "Responses: the tally × response, units shown.",
    "ta-reports-section":
        "FQ (print order of the tally's tables) and TF (the bin the statistical checks "
        "and the fluctuation chart follow), typed per tally and checked against its bins. "
        "Empty: MCNP's defaults.",
    # ---------------------------------------------------------------- Modifiers
    "mod-title":
        "A library of reusable tally modifiers, kept outside the deck:\n"
        "binnings (E / T / C card bounds), multipliers (FM: constant × reactions, e.g. "
        "atom density × σ(n,γ) for a reaction rate; EM / TM / CM: a value per bin), "
        "attenuators (FM's thin-layer attenuation), special treatments (FT: named "
        "configurations, collision bins among them) and responses (DE/DF: dose or "
        "detector response tables). Define once here; give them to tallies on the "
        "Tallies tab.",
    # ---------------------------------------------------------------- Physics
    "Particles transported (MODE)":
        "MODE (§5.7.1) lists the particles MCNP follows. A particle not on MODE is not "
        "made: with MODE N, neutron captures make no photons. MODE N P transports both "
        "and makes photons from neutron reactions; add E for electrons (photons then "
        "make them, otherwise MCNP uses the thick-target bremsstrahlung approximation).",
    "Cell parameters":
        "Per-cell physics parameters, on the cell cards or as data cards with one entry "
        "per cell: TMP (free-gas temperature), U / FILL (universes), NONU (fission as "
        "capture), PD / DXC (detector and DXTRAN contributions) … Hover a column header "
        "for its meaning.",
    # ---------------------------------------------------------------- VR
    "Importances and cell parameters":
        "Variance reduction per cell (§5.12). IMP:p is the cell's importance for "
        "particle p: entering a cell of higher importance splits a particle into "
        "I_new/I_old copies of proportionally less weight; lower importance plays "
        "Russian roulette. Keep neighbouring importances within a factor of ~2–4 and "
        "roughly ∝ 1/(flux reaching the tally). IMP = 0 kills: the outside world.",
    "Weight-window mesh":
        "Weight windows (WWN / WWINP, §5.12.3): bounds on particle weight per region and "
        "energy. Above the window a particle splits, below it plays roulette, so weights "
        "stay where the tally needs them. A mesh-based window file (wwinp) is made by "
        "MCNP's generator, by the Deterministic Solve (CADIS) or from an FMESH (Outputs). "
        "WWP links it into the deck.",
    # ---------------------------------------------------------------- Deterministic
    "What to compute":
        "A deterministic S_N (discrete ordinates) solve of the deck on a voxel mesh with "
        "multigroup cross sections — minutes instead of a Monte Carlo run, with "
        "discretisation error instead of statistical error.\n"
        "Forward: the flux and the tallies, as a quick surrogate for MCNP.\n"
        "CADIS: the adjoint (importance) for one tally → weight windows and a biased "
        "source for it.\n"
        "FW-CADIS: forward + adjoint → windows that even out the precision over several "
        "tallies or an FMESH.",
    "ds-tallies":
        "The deck's tallies the solve estimates (forward) or aims at (CADIS: one; "
        "FW-CADIS: several, or an FMESH). Greyed tallies can't be represented on the "
        "mesh (the reason is given).",
    "Mesh":
        "The voxel mesh the S_N equations are solved on. Voxels mixing several cells "
        "get volume-fraction-weighted cross sections; finer meshes cost memory and time "
        "∝ voxels × directions × groups.",
    "Cross sections":
        "Multigroup cross sections collapsed from the ACE tables of your xsdir: the "
        "continuous-energy data averaged over each group with a weighting spectrum, "
        "self-shielded for resonances, with Legendre scattering moments up to the "
        "scattering order.",
    "Solver":
        "How the S_N equations are discretised and iterated: the angular quadrature "
        "(directions), the spatial scheme, the iterative solver and acceleration, and "
        "the convergence tolerance.",
    "Run":
        "Start, follow and stop work: MCNP, the mesher or the Deterministic Solve, on "
        "this computer or on a cluster.",
    "ds-run":
        "The solve runs from the Run tab (here, or on a cluster under MPI) with the "
        "settings of this tab; its log and result come back here.",
    "ds-result-section":
        "The solve's result: tally estimates, the flux / importance on a slice, the "
        "weight windows (CADIS), and — for MODE N P decks — where the secondary photons "
        "that matter are born.",
    # ---------------------------------------------------------------- Parameterization
    "Placeholders":
        "A parameter study: type {name} anywhere in the deck (e.g. a radius, a density) "
        "and give it values here; Generate writes one deck per combination. {name:.4e} "
        "formats the value. Placeholders in one group change together (row by row); "
        "groups combine as all permutations.",
    "grp-section":
        "A group is a table: each row is one case for all of its parameters together. "
        "Several groups multiply (every row of one with every row of another).",
    "study-decks":
        "The decks the study makes, one per combination, with a preview of what "
        "changes in each; written into a zip with a manifest (CSV of the values).",
    # ---------------------------------------------------------------- Reports
    "Print tables":
        "The PRINT card (§5.13.3) picks which of OUTP's numbered tables MCNP prints. "
        "Without a PRINT card MCNP prints the basic tables plus the defaults; PRINT alone "
        "prints everything; PRINT with numbers adds those; negative numbers print "
        "everything except those.",
    # ---------------------------------------------------------------- Run
    "MCNP":
        "Where MCNP is, for runs here and for the plotter's source points. Its cross "
        "sections are the xsdir the suite reads (Data tab): named on the execution line "
        "(xsdir=…) with its folder as DATAPATH. Environment variables are set for MCNP's "
        "process (a DATAPATH among them takes over).",
    # ---------------------------------------------------------------- Outputs
    "out-tallies-section":
        "The run's tallies from MCTAL: each value is per source particle (or per "
        "second, scaled), with MCNP's relative error R = σ/mean. MCNP's guidance: "
        "R < 0.1 for a reliable result (< 0.05 for point detectors), and the 10 "
        "statistical checks passed.",
    "out-tally-section":
        "One tally's bins plotted with ±1σ error bars. Divide by bin width for a "
        "spectrum (per MeV, per lethargy) — a raw bin value grows with the bin's width.",
    "out-tfc-section":
        "Is the tally's confidence interval to be trusted? The tally fluctuation chart "
        "(mean, relative error, variance of the variance, figure of merit against "
        "histories; the last half, where MCNP judges, shaded) and MCNP's ten statistical "
        "checks of its TFC bin. With the run's OUTP these are MCNP's own verdicts; with "
        "MCTAL alone they are worked out from its chart, and the VOV and PDF-slope checks "
        "can't be told. A missed check means rare large scores are undersampled: run "
        "longer or improve the variance reduction before believing the error.",
    "out-kcode-section":
        "Criticality run: keff per cycle from the three estimators (collision, "
        "absorption, track length) and their combined average over active cycles, and "
        "the Shannon entropy of the fission source: inactive cycles must outlast the "
        "entropy's settling, or the active keff is biased.",
    "rx-section":
        "Reactor quantities from a KCODE run: tallies per second at a thermal power "
        "(source rate S = P·ν̄ / (Q·keff)), and the diffusion-theory buckling — "
        "geometric B²_g from the core shape and material B²_m from the core's group "
        "constants — so the run can be compared with one- and two-group theory.",
    "wwg-section":
        "Weight windows from this run's FMESH flux (MAGIC method): lower bounds ∝ "
        "flux^p, normalised at the source, so particles split as they move into "
        "low-flux regions. Iterate: run with the windows, tally again, regenerate.",
}

# a card's catalogue block: what the card is for (the ⓘ on its title)
CARDS = {
    "SDEF": "The general source (§5.8.1): where particles start (POS, or a cell / surface / "
            "volume via CEL, SUR, X/Y/Z, RAD, EXT, AXS), with what energy (ERG), direction "
            "(DIR, VEC), time (TME), weight (WGT) and particle type (PAR). Any variable can "
            "be a value, a distribution (Dn) or depend on another (Fvar=Dn).",
    "KCODE": "Criticality calculation (§5.8.10): NSRCK histories per cycle, initial keff "
             "guess RKK, IKZ inactive cycles (source converging, no tallies), KCT total "
             "cycles. Each cycle's fission sites become the next cycle's source.",
    "KSRC": "Initial source points for KCODE (x y z triples), in fissile material.",
    "KOPTS": "Criticality options (§5.8.12): adjoint-weighted kinetics parameters (KINETICS, "
             "PRECURSOR), fission-matrix calculations (FMAT), source-convergence checks.",
    "HSRC": "The mesh for the Shannon entropy of the fission source (§5.8.13), MCNP's "
            "convergence indicator; by default MCNP picks one.",
    "SSW": "Surface source write (§5.8.8): record particles crossing surfaces to a file "
           "(WSSA) to restart them later with SSR — e.g. split a long shielding problem.",
    "SSR": "Surface source read (§5.8.9): start particles from a recorded surface source, "
           "optionally transformed (TR) or subsampled.",
    "SC": "A comment printed with source distribution n in the output.",
    "PHYS": "Physics options for one particle (§5.7.2): energy limits, which processes are "
            "treated in detail (e.g. photon Doppler broadening, electron production), and "
            "how tables and models hand over.",
    "MODE": "The particles transported (§5.7.1).",
    "CUT": "Cutoffs (§5.7.4): a particle is killed past time T, below energy E, or when "
           "its weight falls below WC2 (roulette to WC1). Raising the energy cut-off "
           "speeds shielding runs but loses what low-energy particles would score.",
    "TMP": "Free-gas temperatures per cell (MeV, kT; 2.53e-8 MeV = 293.6 K) (§5.7.5): "
           "thermal motion of the target nuclei in elastic scattering. S(α,β) (MT) "
           "replaces it for bound atoms.",
    "THTME": "Times at which the TMP temperatures apply (shakes).",
    "DBRC": "Doppler-broadening rejection correction (§5.7.7): exact resonance elastic "
            "scattering of heavy nuclides with thermal motion (important for U-238 "
            "resonances in hot fuel).",
    "TOTNU": "Use total ν (prompt + delayed) for fission neutrons (the default) or prompt "
             "only (TOTNU NO).",
    "FMULT": "Fission multiplicity data (§5.7.9): how many neutrons a fission releases, "
             "for correlated-neutron (coincidence) work.",
    "ACT": "Delayed particles from activation and fission products (§5.7.3): delayed "
           "neutrons and gammas, with or without the time dependence.",
    "MPHYS": "Turn physics models on (MPHYS ON) for energies or particles without tables.",
    "LCA": "Intranuclear-cascade model options (Bertini, ISABEL, CEM, INCL) for high-energy "
           "reactions without tables.",
    "LCB": "Energies at which the cascade models hand over to each other and to tables.",
    "LCC": "INCL / ABLA model parameters.",
    "LEA": "Evaporation, Fermi breakup and de-excitation options after a cascade.",
    "LEB": "Level-density parameters of the evaporation model.",
    "TROPT": "Transport options (§5.7.10): switch off multiple scattering, energy straggling "
             "or nuclear interactions for charged particles, e.g. for benchmarks.",
    "FIELD": "A gravitational field acting on neutral particles (ultracold neutrons).",
    "COSYP": "Prefix of COSY INFINITY transfer maps for charged particles in magnets.",
    "RAND": "The random-number generator (§5.13.2): GEN (8 = SFC-64, the recommended one; "
            "1–7 the older LCGs), the seed, the stride (numbers reserved per history) and "
            "the history to start at — repeat a single history for debugging.",
    "LOST": "How many lost particles (geometry errors: a particle in no cell or two) MCNP "
            "tolerates before stopping, and how many it reports in detail. A lost particle "
            "means overlapping or undefined geometry: fix it, don't raise the limit.",
    "DBCN": "Debug options (§5.13.11): event logs for histories, geometry checks, the "
            "random number to start at; entry 6 sets the underflow limit of the "
            "weight-window and score arithmetic.",
    "NPS": "The number of histories (source particles) to run (§5.13.1.1). The relative "
           "error of a tally falls as 1/√NPS.",
    "CTME": "Stop after this many minutes of computer time (§5.13.1.2).",
    "STOP": "Stop when a tally's relative error reaches a target (Fn e), after NPS "
            "histories, or after CTME minutes — whichever comes first (§5.13.1.3).",
    "VAR": "Turn variance reduction off for the whole problem (VAR RR=OFF), e.g. to check "
           "that it doesn't bias an answer.",
    "WWP": "Weight-window parameters (§5.12.3): the upper bound (WUPN × lower), how far a "
           "particle may survive roulette, whether the windows are cell- or mesh-based "
           "(IWWWN / −1 for a wwinp file) and when they act (collisions, surfaces).",
    "WWE": "The energy groups of cell-based weight windows.",
    "WWT": "The time groups of cell-based weight windows.",
    "WWG": "MCNP's weight-window generator (§5.12.4): runs the problem, estimates each "
           "region's importance for a tally, writes wwout for the next run.",
    "WWGE": "Energy bins for the generated weight windows.",
    "WWGT": "Time bins for the generated weight windows.",
    "MESH": "The superimposed mesh for the weight-window generator (rectangular or "
            "cylindrical).",
    "ESPLT": "Energy splitting and roulette: split particles as they slow below an energy, "
             "roulette above.",
    "TSPLT": "Time splitting and roulette.",
    "VECT": "Reference vectors for the exponential transform (EXT cell parameter): bias "
            "path lengths along a direction.",
    "DXT": "DXTRAN spheres (§5.12.10): at each collision a particle is deterministically "
           "sent to a small sphere around a hard-to-reach region (with the right weight). "
           "Good for small, distant tallies; the inner sphere must enclose the tally.",
    "DD": "Detector and DXTRAN diagnostics: roulette small contributions (cheaper) and "
          "print where large ones come from.",
    "BBREM": "Bremsstrahlung biasing: favour the more energetic photons electrons emit.",
    "PIKMT": "Photon-production biasing (§5.12.15): sample the photon-producing reactions "
             "of each nuclide in proportion to given weights, not their cross sections.",
    "SPABI": "Secondary-particle biasing: split or roulette secondaries at birth by energy.",
    "PRDMP": "When MCNP prints tallies, writes the restart file (RUNTPE) and MCTAL "
             "(§5.13.5). The 3rd entry ≠ 0 writes MCTAL — the file the Outputs tab reads.",
    "PTRAC": "Particle-track output (§5.13.6): an event file of the histories you filter "
             "for (by event type, particle, cell, surface, tally …), for debugging or "
             "visualisation. It can be huge: filter hard, limit with MAX.",
    "TALNP": "Don't print the bins of these tallies in OUTP (they're still in MCTAL).",
}

# =============================================================================== controls
TIPS = {}

# ---------------------------------------------------------------- shell: editor, rail, files
TIPS.update({
    "open": "Open an MCNP input deck (.i, .inp, .txt, .mcnp) from your computer into the "
            "editor. To work on decks in a folder, use the project browser (folder button) "
            "instead: saving then writes back to the file.",
    "save": "Save the deck: back to its file when it was opened from the project browser, "
            "otherwise downloaded. ● beside the name means unsaved edits.",
    "files-path": "The folder whose decks (*.i) the browser lists, each with the outputs "
                  "MCNP wrote for it (grouped by MCNP's naming and by content).",
    "rail:Geometry": "Geometry — load CAD or decks, repeated structures (pins, lattices, "
                     "cores), transformations (TR / TRCL), volumes, boundary conditions, "
                     "renumbering.",
    "rail:Materials": "Materials — the xsdir (which data tables load), the material library, "
                      "the deck's M / MT cards, cell assignments, depletion (BURN), cross "
                      "sections.",
    "rail:Sources": "Source — SDEF and its distributions (decay sources among them), "
                    "criticality (KCODE / KSRC), arbitrary surface sources (SSR).",
    "rail:Bateman": "Bateman — decay an inventory (daughters grown in) and look at it any "
                    "time: over time, what decayed into what, what it emits and who emits it; "
                    "keep it as a decay source or a material.",
    "rail:Tallies": "Tallies — what MCNP measures (F1–F8, FMESH), with their bins, "
                    "multipliers, responses, units and modifier cards.",
    "rail:Modifiers": "Modifiers — the library of binnings, multipliers, attenuators and "
                      "special treatments (given to tallies on the Tallies tab).",
    "rail:Responses": "Responses — dose and detector response functions (DE / DF tables): "
                      "ICRP, ANSI, ASTM E722 and your own.",
    "rail:Physics": "Physics — MODE (which particles), per-particle physics (PHYS, CUT), "
                    "thermal treatment, models, random numbers, debugging.",
    "rail:Deterministic": "Deterministic Solve — an S_N flux / importance solve of the deck: "
                          "a fast forward estimate, or CADIS weight windows for MCNP.",
    "rail:VR": "Variance Reduction — run length (NPS, CTME, STOP), importances, weight "
               "windows, DXTRAN, biasing.",
    "rail:Parameterization": "Parameterization — {placeholders} in the deck and the "
                             "parameter studies that generate many decks from one.",
    "rail:Reports": "Reports — which output tables MCNP prints (PRINT), MCTAL / restart "
                    "dumps (PRDMP), particle-track files (PTRAC).",
    "rail:Run": "Run — start MCNP, the mesher or the Deterministic Solve, here or on a "
                "cluster, and follow them.",
    "rail:Outputs": "Outputs — a run's tallies, errors and convergence, KCODE, reactor "
                    "quantities, 3-D mesh results, weight windows from FMESH.",
    "theme-open": "Theme — the colours of the whole suite (pick, edit, save your own).",
    "theme-pick": "The theme to preview and edit; Use this theme applies it (the page "
                  "reloads so the plots and 3-D views take it too).",
    "theme-hex": "This role's colour (#rrggbb). Contrast problems between text and its "
                 "backgrounds are listed below.",
    "theme-name": "A name for Save as: your edits become a new theme.",
    "theme-save": "Save the edited colours as a new theme under the name beside it.",
    "theme-delete": "Delete this theme (built-in themes can't be deleted).",
    "theme-use": "Make this theme the one in use (reloads the page).",
})

# ---------------------------------------------------------------- the plotter
TIPS.update({
    "geo-show": "What the plotter draws: the editor's deck (its cells, live as you edit), "
                "the CAD file you loaded, or the last tetrahedral mesh.",
    "geo-render": "How the deck is drawn. Solids: exact CAD solids per cell (slow for big "
                  "lattices). Ray trace: a picture traced through the CSG like MCNP "
                  "tracks particles — fast at any size. Slices: 2-D cuts at the cut "
                  "planes, overlaps red and undefined space black (a geometry check).",
    "geo-mesh-style": "How a tetrahedral mesh is drawn: solid parts, with tet edges, or "
                      "edges only.",
    "src-on": "Draw the deck's source particles in the plotter: points coloured by energy "
              "— MCNP's own first N source particles when MCNP is set up in the Run tab, "
              "else the suite's own sample of the SDEF.",
    "src-n": "How many source particles to draw (histories 1 … N).",
    "geo-goto": "Open the Geometry tab, where CAD files are loaded and meshes made.",
    "geo-p1-f": "Where cut plane 1 sits across the model (drag). Everything on the far side "
                "of the plane is cut away; with Slices, the 2-D cut at this position.",
    "geo-p2-f": "Where cut plane 2 sits across the model (drag).",
    "geo-p3-f": "Where cut plane 3 sits across the model (drag).",
})

# ---------------------------------------------------------------- Geometry tab
TIPS.update({
    "geo-cad-upload": "Open a CAD file (STEP / BREP exact; 3MF, STL, OBJ triangles) or an "
                      "MCNP deck. A deck's cells and surfaces replace the editor's after you "
                      "confirm; CAD parts are shown first for materials and conversion.",
    "geo-cad-unit": "The length unit of STL / OBJ files (they carry none). MCNP works in cm.",
    "geo-cv-macro": "Write MCNP macrobodies (RPP, RCC, BOX, …) where a part is one, instead "
                    "of the equivalent planes and cylinders: shorter, readable cell cards.",
    "geo-cv-cancel": "Stop the conversion that is running.",
    "geo-export-void": "Export void cells too (otherwise only cells with material).",
    "geo-mesh-replace": "Put the mesh into the deck: an EMBED card, the pseudo-cells "
                        "(one per part) and the fill / background cells, as chosen beside it.",
    "geo-mesh-where": "Where the mesh goes: as the whole geometry, or into a universe "
                      "filled into a cell of the existing deck (cells around it are carved).",
    "geo-mp-col": "The per-part setting to set for every part the table shows.",
    "geo-mp-val": "The value for that column (blank: the all-parts value applies).",
    # repeated structures
    "rg-new-pin": "Define a pin: concentric cylinders about z (a universe, U=) ready to "
                  "fill lattice elements. Its regions are void until given materials in "
                  "Materials › Cell assignments.",
    "rg-new-lat": "Define a lattice (LAT=1 square or LAT=2 hexagonal) of pins or of other "
                  "lattices; then pick elements on its board and fill them.",
    "rg-edit": "Edit the picked unit's definition (radii, region names, pitch, size …). "
               "Materials already given are kept.",
    "rg-axial": "Cut the picked unit into zones along z (pz planes): each zone holds its own "
                "copy, which can be held at its own temperature.",
    "rg-with": "What the picked elements get: any unit that isn't this lattice or holds it "
               "(MCNP forbids a universe inside itself).",
    "rg-fill-els": "Put the chosen unit in the picked elements (and their mirror images "
                   "when Mirror is on): the FILL array of the lattice cell is rewritten.",
    "rg-bg-els": "Put the lattice's background unit back in the picked elements.",
    "rg-unpick": "Unpick every element (Escape does the same).",
    "rg-box-half": "Half the box's width in x and y (cm): the box is centred on the z "
                   "axis. Defaults to hold the unit (a lattice's window, a pin's outer "
                   "radius × 1.26).",
    "rg-box-z0": "Bottom of the box (cm). A stack's default reaches one zone below its "
                 "zones.",
    "rg-box-z1": "Top of the box (cm).",
    "rg-fill": "Put the picked unit in the real world: in a new cell (an RPP box, FILL=u) "
               "cut out of the cells it overlaps — those get the box's outside added to "
               "their geometry — or in the cell of the deck picked (it becomes void with "
               "FILL=u).",
    "rg-del": "Delete the picked unit from the deck (refused while something uses it).",
    "rg-bg": "The element every position of the lattice holds unless another unit is "
             "filled there.",
    "rg-mirror": "Symmetry while filling: each picked element's mirror images (quarter / "
                 "eighth core for square, sixth for hexagonal) get the same unit.",
    "rg-cell": "Where the unit goes: a new box cell made around it (the default), or a "
               "cell of the deck (FILL=u on it).",
    "rg-pin-name": "A name for the pin; it becomes the universe's $ comment.",
    "rg-pin-addrow": "Add a ring (another cylinder) to the pin.",
    "rg-pin-write": "Write the pin's universe (cells, surfaces) into the deck.",
    "rg-pin-cancel": "Close without writing.",
    "rg-lat-name": "A name for the lattice; it becomes the universe's $ comment.",
    "rg-lat-type": "Square (LAT=1) or hexagonal (LAT=2) elements.",
    "rg-lat-nx": "Elements across (x).",
    "rg-lat-ny": "Elements up (y).",
    "rg-lat-rings": "Rings around the centre element (a hexagonal assembly of R rings has "
                    "3R(R+1)+1 elements).",
    "rg-lat-theta": "Orientation of the hexagons: pointy (rows along x) or flat. A core of "
                    "hexagonal assemblies wants flat elements.",
    "rg-lat-bg": "The unit every element holds at first (change elements on the board).",
    "rg-lat-pitch": "Distance between element centres (cm).",
    "rg-lat-nz": "Layers of elements in z (k). One: the elements are infinite in z (the box "
                 "that holds the lattice cuts them). More: each element is bounded by two pz "
                 "planes, the lattice is centred on z = 0 and each layer is filled on its own.",
    "rg-lat-hz": "Each layer's height (cm): the element's extent in z.",
    "rg-layer": "Which layer (k) the board shows and Fill changes. Every layer: a fill goes "
                "into each layer alike, and elements that differ from layer to layer are "
                "hatched.",
    "rg-lat-write": "Write the lattice and its container into the deck.",
    "rg-lat-cancel": "Close without writing.",
    "rg-stk-name": "A name for the axial stack.",
    "rg-stk-lo": "Bottom of the zoned height (cm, in the frame of the cell the stack fills).",
    "rg-stk-hi": "Top of the zoned height (cm).",
    "rg-stk-n": "How many equal zones between bottom and top (planes pz between them).",
    "rg-stk-write": "Write the stack (a universe of pz-bounded zones, each filled with a "
                    "copy of the unit) into the deck.",
    "rg-stk-cancel": "Close without writing.",
    "rg-split": "Split each ticked zone in two at its middle.",
    "rg-rebuild": "The base unit was edited by hand: rewrite every zone's copy from the base "
                  "(and its materials at the zones' temperatures).",
    # transformations
    "tr-what": "Move one cell (its TRCL: the cell and what fills it), move what fills a "
               "cell inside it (the transformation on FILL=u, the cell staying put), or edit "
               "a TR card that surfaces, TRCL=n cells or fills use (moving all of them).",
    "tr-target": "The cell, filled cell or TR card to edit. 'moved': it has a "
                 "transformation already.",
    "tr-dx": "x of the moved origin (cm): where the cell's own (0,0,0) ends up.",
    "tr-dy": "y of the moved origin (cm).",
    "tr-dz": "z of the moved origin (cm).",
    "tr-ax": "Rotation about the global x axis (degrees, right-handed: y turns towards z). "
             "Applied first.",
    "tr-ay": "Rotation about the global y axis (degrees: z turns towards x). Applied "
             "after x.",
    "tr-az": "Rotation about the global z axis (degrees: x turns towards y). Applied last.",
    "tr-apply": "Write the transformation: *TRCL=(…) on the cell or the TRn card. No move "
                "at all removes the TRCL.",
    "tr-copy": "Add a moved copy of the cell: n LIKE cell BUT *TRCL=(…). The cell it lands "
               "in must exclude it (#n), or the two overlap.",
    # volumes
    "vol-n": "How many random points to sample in the problem's box. The estimate's "
             "standard deviation falls as 1/√points; small cells need more.",
    "vol-go": "Sample points uniformly in the box around the real-world cells and count "
              "those in each cell: volume = box volume × fraction, ± its standard "
              "deviation.",
    "vol-use": "Write the estimate as VOL for the ticked cells.",
    # boundaries
    "hist-on": "The open deck's history, drawn in the plotter: revisions top to bottom "
               "(fundamental changes; a fork is a parallel line of development), each "
               "revision's configurations along its row (the same revision set up another "
               "way: named variants, a parameter study's cases, depletion steps), what "
               "changed in each. On for a deck with none, it starts one (foo.mcnph beside "
               "foo.i; the deck as it is becomes r1).",
    "hist-start": "Start this deck's history: foo.mcnph beside it, the deck as it is r1.",
    "hist-msg": "The commit's name: what changed, in a few words (rods out, 4.2 % "
                "enrichment). Left blank, a new revision is named by what changed in the "
                "deck; a configuration needs one.",
    "hist-commit": "A fundamental change: the editor's deck becomes a new revision under "
                   "the one checked out (under a configuration: from it; under an older "
                   "revision: a fork). foo.i is saved with it.",
    "hist-commit-cfg": "The same revision set up another way (rods in / rods out, another "
                       "source): the editor's deck becomes a configuration of the checked-"
                       "out revision, drawn in its row. It needs a name. Any configuration "
                       "can be checked out and committed from as a new revision.",
    "hist-file": "Outputs lying in the deck's folder are filed under the revision or "
                 "configuration that made them, found by comparing their input echo with "
                 "each one (and with a study's cases: a case found is committed as a "
                 "configuration); moved into foo.history/<id>/ and recorded with their "
                 "SHA-256.",
    "hist-dirty-commit": "Commit the changes as a new revision (named by the box above, or "
                         "by what changed), then check out what was clicked.",
    "hist-dirty-cfg": "Commit the changes as a configuration of the checked-out revision "
                      "(named by the box above), then check out what was clicked.",
    "hist-dirty-drop": "Throw the changes away and check out what was clicked.",
    "hist-dirty-cancel": "Keep the changes; check nothing out.",
    "hist-comment": "Notes on the checked-out revision or configuration (kept in "
                    "foo.mcnph).",
    "hist-comment-save": "Keep the comment.",
    "run-hist-name": "The commit's name: blank for a revision names it by what changed; a "
                     "configuration needs one.",
    "run-hist-rev": "The changes are a fundamental change: commit them as a new revision, "
                    "then run (the run's outputs are filed under it).",
    "run-hist-cfg": "The changes are the same revision set up another way: commit them as a "
                    "configuration of it, then run.",
    "run-hist-cancel": "Don't run.",
    "grid-on": "Draw the mesh grids over the deck: each FMESH tally, the MESH card (the "
               "weight-window generator's mesh) and the weight-window file the Variance "
               "Reduction tab names — in 3-D as lines on each mesh's outer faces (cut with "
               "the cut planes), in Slices as the mesh cells' boundaries where the slice "
               "crosses them. An FMESH with TR = n is placed by the deck's TRn. The "
               "read-out names each in its colour and warns of a mesh partly outside the "
               "geometry (in no cell, or where its particle has zero importance): at once "
               "from points spread through it (≈), then exactly (to 0.01 % of its volume, "
               "worked out in the background, box by box); the status bar says when the "
               "exact share turns a warning on or off.",
    "bc-on": "Draw the deck's boundary conditions: mirror (*) surfaces tinted blue with "
             "the model mirrored beyond them, faint (what a particle sees there); periodic "
             "pairs violet with the model repeated one period beyond each, joined by a "
             "line; white (+) surfaces frosted.",
    "geo-refresh": "Draw the deck again from scratch: what was built for the last drawing "
                   "(solids, the ray tracer's or the slices' reading of the deck) is thrown "
                   "away and made again from the editor's text and the files next to it.",
    "chk-lines": "How many lines to trace through the geometry (random directions and "
                 "places): more find smaller problems and estimate their size better.",
    "chk-go": "Check the deck as it is in the editor: the lines (they stop on their own "
              "after two minutes with what they found) and, in the background meanwhile, "
              "the full check (after ten minutes at most).",
    "chk-stop": "Stop both checks; what the lines found by then is shown.",
    "bc-show": "List only surfaces bounding the problem (used by a zero-importance cell, or "
               "with a boundary already), or every surface.",
    "bc-none": "Back to an ordinary surface: particles crossing into the outside are killed.",
    "bc-spec": "Specular reflection (*n): a mirror. Use on planes of symmetry to model half "
               "or a quarter of a symmetric problem.",
    "bc-white": "White boundary (+n): a particle comes back with a cosine distribution, "
                "forgetting its direction. Approximates an infinite lattice of cells.",
    "bc-per": "Periodic (n −k): a particle leaving through this plane comes in through its "
              "partner. Planes only, no TR, one zero-importance cell on a side.",
    # cells and surfaces
    "ref-kind": "Look up a cell or a surface.",
    "ref-id": "The cell or surface number to look up (with its comment).",
    "ref-dep": "What uses it, and what uses those (e.g. cells bounded by a surface, tallies "
               "on those cells).",
    "ref-how": "Renumber the picked one, or a whole range of numbers.",
    "ref-new": "The new number (must be free).",
    "ref-lo": "First number of the range to renumber.",
    "ref-hi": "Last number of the range.",
    "ref-start": "The number the first of the range becomes; the rest follow in order.",
    "ref-go": "Renumber everywhere the deck names it: cards, complements, LIKE, tallies, "
              "source, SSW / SSR, PTRAC …",
})

# ---------------------------------------------------------------- Materials tab
TIPS.update({
    "xsdir-path": "Path of MCNP's xsdir (or xsdir_mcnp6.x). Runs here use it too: its "
                  "folder is their DATAPATH and its name goes on the execution line; the "
                  "tables it lists are the only ones a run can use.",
    "xsdir-load": "Read the xsdir: the materials then show which table each nuclide loads, "
                  "and the cross-section plots and S(α,β) choices come from it.",
    "lib-filter": "Find library materials by composition: element or nuclide, a comparison "
                  "and a fraction (weight unless 'atom'), several joined by commas. "
                  "E.g.  Fe >= 0.5, B-10 > 1e-3 atom, Gd > 0.",
    "lib-dup": "Copy the ticked materials into your own library, where you can edit them.",
    "lib-del": "Delete the ticked materials that are your own (built-in ones stay).",
    "lib-select": "Write each ticked library material into the deck as its next M card "
                  "(with a comment saying where it came from).",
    "nm-new": "Build a material of your own from the chart of nuclides, in the Data tab "
              "(a decayed one: the Bateman tab).",
    "mat-mt": "S(α,β) thermal-scattering tables for this material (MT card, §5.6.2). Below "
              "a few eV a bound nucleus scatters as part of its molecule or crystal "
              "(hydrogen in water ≠ hydrogen in polyethylene ≠ free hydrogen): without MT, "
              "MCNP treats it as a free gas, which is wrong for thermal spectra. ★: fits "
              "the composition. Pick the temperature closest to the material's.",
    "ca-all": "Tick every cell the filter row lets through.",
    "ca-none": "Untick all cells.",
    "ca-rho": "The density to assign. MCNP: negative = g/cm³, positive = atoms per barn·cm "
              "(10²⁴ atoms/cm³) — the unit beside picks which is written.",
    "ca-unit": "Mass density (g/cm³, written negative) or atom density (atoms/b·cm, "
               "written positive).",
    "ca-void": "Make the ticked cells void (material 0, no density): particles stream "
               "through without interacting.",
    "ca-go": "Give the ticked cells the material picked in Materials in the deck, at this "
             "density.",
    "xs-secondary": "Right axis: the macroscopic Σ = Σᵢ Nᵢσᵢ (1/cm) or its inverse, the mean "
                    "free path λ = 1/Σ (cm, the average distance to the next interaction).",
    "xs-n-reactions": "Neutron reactions to draw: total, elastic, capture (n,γ), fission, "
                      "inelastic … Line styles tell them apart, colours the nuclides.",
    "xs-p-reactions": "Photon reactions to draw: coherent (Rayleigh), incoherent (Compton), "
                      "photoelectric, pair production.",
    # the Data tab
    "da-mode": "New material: chart clicks build a material for the library. Deck cells: the "
               "picked cells' nuclides are shown (read only).",
    "da-view-tab": "What the plotter shows of the ticked nuclides: cross sections (with the "
                   "material's or cells' Σ), decay, neutron reactions and Q values, excited "
                   "states, isomeric branching, fission yields.",
    "da-particles": "Which particles' emissions the decay plot shows.",
    "da-yield-kind": "Chain: the yields of a mass number summed; cumulative: a product made "
                     "directly or by its precursors' decay; independent: made directly.",
    "da-yield-at": "Incident neutron energies (MeV, comma-separated) to interpolate the "
                   "yields at, linearly between the tabulated ones; plotted and tabled with "
                   "them.",
    "da-scheme": "Chart colouring: decay mode, half-life, or natural abundance.",
    "da-z": "Proton number Z: centres the chart on it (the valley of stability for N).",
    "da-n": "Neutron number N (A = Z + N): centres the chart on it.",
    "da-name": "The new material's name in your library.",
    "da-basis": "Whether the fractions are atom or weight fractions (normalized).",
    "da-add": "Add the material to your library (Materials › Material library: Add to Deck "
              "from there).",
    "da-cells": "The deck's cells with a material: their nuclides are listed, outlined on the "
                "chart and their materials plotted in Cross sections.",
    "da-rho": "The new material's density (g/cm³) for its macroscopic Σ and mean free path "
              "(none: σ only).",
    "da-rx-calc": "A reaction: target(projectile,ejectiles)residual — Li-6(n,t)He-4, or "
                  "U-238(n,γ) with the residual worked out — or n + B-10 -> a + Li-7. Light "
                  "particles: n p d t 3He (h) α (a) γ (g).",
    "ca-to-data": "Open the Data tab on the ticked cells: their nuclides on the chart of "
                  "nuclides, their cross sections and nuclear data.",
    "rail:Data": "Data — nuclear data: the chart of nuclides, a new material built from it, "
                 "cross sections, decay, reactions and Q values, excited states, isomeric "
                 "branching and fission yields of any nuclide or of the deck's cells.",
    # burn
    "burn-power": "POWER: total recoverable fission power of the whole system (MW), "
                  "default 1. Fluxes are normalised to it.",
    "burn-q": "BOPT b1: multiplier on the recoverable energy per fission (Q values).",
    "burn-tier": "BOPT b2: fission products tracked — Tier 1: 12 with the most effect on "
                 "keff; Tier 2: more; Tier 3: every product with yields in CINDER90.",
    "burn-order": "BOPT b2: how the output inventory is sorted.",
    "burn-models": "BOPT b3: what MCNP does for nuclides with no tabular cross sections: "
                   "stop, drop them (atom fraction 0), or use models and CINDER90's own "
                   "group data.",
    "burn-af1": "AFMIN af1: atom fractions below this are set to 0 (keeps trace nuclides "
                "out of transport).",
    "burn-af2": "AFMIN af2: decay-chain convergence criterion of CINDER90.",
    "burn-each": "Print the full inventory after every time step (BOPT b2 negative), not "
                 "only at the end.",
    "burn-omit": "OMIT: nuclides of a material kept in the depletion but left out of "
                 "transport (no tables): m n za1 za2 …, m = −1 for every MAT material.",
    "burn-add": "Add a time step (a copy of the last one).",
    "burn-remove": "Delete the BURN card from the deck.",
    "act-fission": "Delayed particles made by fission products (FISSION; MCNP's default: "
                   "neutrons). None ticked: none; all: all.",
    "act-nonfiss": "Delayed particles made by activation products — residuals of non-fission "
                   "reactions (NONFISS; default none).",
    "act-dn": "Delayed-neutron data (DN): library (ACE, fission only; the default), model "
              "(delay_library_v5.dat, fission and activation), both (model where no "
              "library), or as prompt.",
    "act-dg": "Delayed gammas (DG): none (the default), lines (cindergl.dat line data with "
              "the model; detailed, slow) or 25-group model emission (fast). Fixed-source "
              "problems only.",
    "act-thresh": "The fraction of the strongest delayed-gamma lines kept (THRESH; 0.95). 1 "
                  "keeps them all — slow, and may run out of memory.",
    "act-dnbias": "Make up to this many delayed neutrons per interaction (DNBIAS, 1–10; "
                  "weights adjust). Empty: analog. Not in KCODE problems.",
    "act-nap": "How many activation products' distributions are computed once and kept "
               "(NAP; 10). NONFISS with DG = lines only.",
    "act-pecut": "Delayed-gamma lines below this energy (MeV) are dropped (PECUT; 0).",
    "act-hlcut": "Decay chains stop at a daughter whose half-life (s) is longer (HLCUT; 0: "
                 "no truncation).",
    "act-sample": "Correlated or uncorrelated (nonfiss_cor) delayed-particle sampling "
                  "(SAMPLE).",
    "act-dneb-add": "Add a delayed-neutron energy bin (weight, upper energy).",
    "act-dgeb-add": "Add a delayed-gamma energy bin (weight, upper energy).",
    "act-remove": "Delete the ACT card from the deck (MCNP's defaults: fission's delayed "
                  "neutrons only).",
})

# ---------------------------------------------------------------- Source tab
TIPS.update({
    "dl-cell": "A cell of the problem (not inside a universe) to spread the source's "
               "starting positions over, uniformly in its volume. Writing sets the SDEF's "
               "position keywords (POS, RAD, EXT, AXS, X, Y, Z, CEL); the rest stays.",
    "dl-new": "Start a new distribution recipe (SI values, SP probabilities, SB bias).",
    "dl-edit": "Open the picked distribution in the editor below.",
    "dl-add": "Write the picked library distribution into the deck as the next free Dn.",
    "dl-del": "Delete the picked distribution (from the deck, or from your library).",
    "dl-name": "A name: written as the SC comment card and shown in SDEF's suggestions.",
    "dl-si-from": "Where the SI values come from: typed in the table, evenly spaced, or "
                  "none (SP is then a built-in function that needs no SI).",
    "dl-si-opt": "How MCNP reads SI (§5.8.3): H — bin bounds, uniform within each bin; "
                 "A — points of a density, linear between them; L — discrete values "
                 "(e.g. gamma lines).",
    "dl-lo": "First value (for H: the lower bound of the first bin).",
    "dl-hi": "Last value.",
    "dl-count": "How many bins (H) or points.",
    "dl-spacing": "Equal steps (linear) or equal ratios (log, for energies over decades).",
    "dl-shortcut": "Write the spacing as MCNP's interpolation shorthand (ni, nilog) instead "
                   "of every value: a shorter card, the same distribution.",
    "dl-sp-from": "Where the probabilities come from: typed, uniform, an equation of the "
                  "variable (integrated over each bin), or an MCNP built-in function "
                  "(SP −k).",
    "dl-sp-preset": "A physics spectrum to start the SP equation from (Maxwell, Watt "
                    "fission, evaporation, Gaussian fusion …), with its parameters.",
    "dl-sp-var": "The equation's variable name (as written in the equation).",
    "dl-fn": "MCNP's built-in source function (SP −k, Table 5.15): −2 Maxwell, −3 Watt, "
             "−4 Gaussian fusion, −5 evaporation, −6 Muir, −21 power law, −31 exponential, "
             "−41 Gaussian …. Its density shows in the equation box below and its "
             "parameters (a, b) in the parameter table, at MCNP's defaults until you type "
             "others.",
    "dl-sb-from": "Bias (SB): sample from another distribution and correct the weight "
                  "(weight × SP/SB), so more particles go where the tally needs them without "
                  "biasing the answer.",
    "dl-sb-preset": "A preset for the bias equation.",
    "dl-sb-var": "The bias equation's variable name.",
    "dl-sb-fn": "Built-in function for the bias: −21 power law (e.g. favour high cosines), "
                "−31 exponential.",
    "dl-write": "Write the distribution into the deck (SI / SP / SB / SC cards).",
    "dl-save": "Save the recipe to your library, to use in other decks.",
    "dl-close": "Close the editor (unsaved changes are dropped).",
    "ks-entries": "The KSRC card's entries: x y z of each point. Written when you press "
                  "Enter or leave the box; empty takes the card out. Find points below "
                  "writes the card for you, one point per line with its cell.",
    "ks-mats": "The fuel: materials with fissile nuclides. A KSRC point goes into each "
               "instance of every cell that holds one.",
    "ks-per": "Points per cell instance (more: spread along the cell's longest direction).",
    "ks-spacing": "Spacing of the search grid (cm). A cell thinner than this can be missed; "
                  "auto picks one from the geometry.",
    "ks-go": "Search the geometry (with repeated structures) for every fuel cell instance.",
    "ks-write": "Write the KSRC card with the points found (each labelled with its cell and "
                "lattice path).",
    "dk-mode": "What the inventory is: an amount of a library material, or a cell's material "
               "(its volume × density).",
    "dk-new-mat": "Make the material in the Data tab: click nuclides on the chart of nuclides, "
                  "give fractions, Add to library; then pick it here.",
    "dk-mass-unit": "A mass (g, kg, mg), or the material's activity at 0 (Bq … Ci, converted "
                    "to a mass by its Bq/g).",
    "dk-libmat": "A library material with radionuclides (greyed: < 1 Bq/g, no activity to "
                 "speak of).",
    "man-page": "The page in view; type a page number and press Enter to go there.",
    "man-zoom": "Zoom in per cent (100 % = the page's printed size). Ctrl/⌘ + wheel or a "
                "trackpad pinch zooms about the pointer; Ctrl/⌘ 0 fits one page.",
    "dk-mass": "How much: library material — type a mass or its activity at 0 (the unit "
               "beside). Cell material: the cell's mass, density × its VOL (estimate VOL in "
               "Geometry › Volumes and areas).",
    "dk-cell": "The cell whose material is the inventory: its density × its VOL gives the "
               "atoms.",
    "dk-wgt": "Ticked: the decay source sets SDEF WGT = its total emission rate (particles/s), "
              "so every tally comes out per second of this source. Unticked: tallies are per "
              "source particle.",
    "dk-particles": "Which emissions the decay source starts (tick several): photons, β⁻ / "
                    "β⁺, spontaneous-fission neutrons … MCNP samples one particle type per "
                    "history with the right probabilities. Emissions above shows them all.",
    "bt-quantity": "What is drawn over time: activity (Bq), atoms, or mass (g).",
    "bt-sankey-min": "Flows smaller than this fraction of the largest (0 to 1, e.g. 1e-6) are left out (a long "
                     "chain's are tiny next to its parent's).",
    "bt-sankey-log": "Link widths on a log scale (1 + decades above the smallest flow shown), so "
                     "narrow decay paths are visible; hovering still gives the atoms.",
    "bt-dep-s": "A fixed-source deck: the source's strength, particles per second (the SDEF "
                "is per source particle). A KCODE deck: the fission power, W. It sets the "
                "flux, so how fast the materials change.",
    "bt-dep-q": "KCODE: the energy each fission gives, MeV (about 200): the power / this is "
                "the fission rate the flux is scaled to.",
    "bt-dep-mats": "The materials whose cells deplete (empty: every material). The others "
                   "keep their composition. With a power, every fissile material must "
                   "deplete (the power counts the depleting cells' fissions).",
    "bt-dep-level": "The lattice whose elements (a core's assemblies) are grouped into "
                    "zones: the outermost one holding a depleting material by default. No "
                    "zones: a cell placed several times depletes as the average of all its "
                    "placements.",
    "bt-dep-ztol": "Elements of one design share a zone when their S_N rates (flux and the "
                   "per-atom rates that matter, every cell, every S_N solve) differ by at most "
                   "this much.",
    "bt-dep-add": "Add a period to the history: cooling after an irradiation, irradiation "
                  "after cooling.",
    "bt-dep-go": "Open the Run tab with Depletion steps picked: the plan runs from there.",
    "bt-dep-start": "Write step 1's deck into the editor: each depleting cell gets its own "
                    "M card, and an F4 per cell with FM bins gives MCNP's reaction rates.",
    "bt-dep-mctal": "The MCTAL of the run of the step's deck (the newest one in the deck's "
                    "folder is filled in).",
    "bt-dep-next": "Read the step's reaction rates from that MCTAL, transmute every cell's "
                   "inventory over the step (Bateman, rates held), and write the next "
                   "step's deck.",
    "run-to-bt": "Back to the Bateman tab, whose source strength (or power) and history "
                 "the plan uses.",
    "bt-cp": "The particle whose emitters are listed.",
    "bt-lo": "Lower end of the energy window (MeV): emissions above it count.",
    "bt-hi": "Upper end of the energy window (MeV), included; empty = no upper end.",
    "bt-name": "What the decay source or the material is called in its library (empty: the "
               "name shown, from the inventory and At).",
    "bt-to-dist": "Add the decay source at At (the particles ticked, their spectra as "
                  "written, WGT if ticked) to the distribution library. Source › "
                  "Distributions › Add to Deck then sets the SDEF's PAR and ERG from it.",
    "bt-to-mat": "Add the inventory at At to the material library as a new material "
                 "(atom fractions; no density: a cell's is set when it is assigned).",
    "ss-par": "The particle type written into the file.",
    "ss-n": "How many particles to sample into the file. MCNP reuses or subsamples them "
            "to match NPS (with the weight corrected).",
    "ss-strength": "Every weight × this: e.g. the source's particles per second, so tallies "
                   "come out per second.",
    "ss-seed": "Random seed (blank: random) — the same seed gives the same file.",
    "ss-ver": "File format: MCNP 6.2–6.3, 6.0–6.1, or like a WSSA file your MCNP wrote "
              "(copied header: MCNPX / MCNP5 too).",
    "ss-template": "A WSSA your MCNP wrote with SSW on this surface: its header is copied.",
    "ss-out": "The file to write (an RSSA / WSSA binary).",
    "ss-stop": "Stop writing the file (nothing is kept of it).",
    "ss-write": "Sample the particles and write the file.",
    "ss-use": "Add SSR OLD=… (with its dummy surface and identity TR: MCNP finds each "
              "particle's cell from its position) to the deck, in place of the SDEF.",
})

# ---------------------------------------------------------------- Tallies tab
TIPS.update({
    "tally-type": "The tally type: what is measured (F1 current, F2 surface flux, F4 cell "
                  "flux, F5 point detector, F6 / F7 energy deposition, F8 pulse height, "
                  "FMESH mesh flux). The number given is the next free one of that type.",
    "tally-particle": "The particle tallied (n neutron, p photon, e electron, h proton …); "
                      "it must be on MODE. F8 often tallies p,e together.",
    "tally-on": "The cells or surfaces to tally over. Each entry is a bin; ( … ) groups "
                "several into one bin. Only cells / surfaces that are part of the geometry "
                "are offered.",
    "tally-at": "F5 point detector: x y z of the point and R0, the radius of a sphere "
                "around it within which the 1/r² score is averaged (needed when the point "
                "is in a scattering medium; 0 in void).",
    "add-tally": "Write the tally card into the deck.",
    "mesh-geom": "The FMESH mesh: rectangular (x y z) or cylindrical (r z θ).",
    "mesh-lo": "Lower corner of the rectangular mesh (cm).",
    "mesh-hi": "Upper corner of the rectangular mesh (cm).",
    "mesh-origin": "Centre of the cylindrical mesh's bottom face (cm).",
    "mesh-axis": "Direction of the cylinder's axis (u v w).",
    "mesh-rh": "The cylinder's radius and height (cm).",
    "mesh-ints": "How many intervals along each mesh direction (voxels = i × j × k). Fine "
                 "meshes need many histories for small errors in every voxel.",
})

# ---------------------------------------------------------------- per-tally tables
for _s in ("binning", "multiplier", "attenuator", "special", "other", "response", "reports"):
    TIPS.update({
        f"ta-{_s}-all": "Tick every tally the table's header filters show.",
        f"ta-{_s}-none": "Untick every tally.",
        f"ta-{_s}-item": ("The card to write on the ticked tallies." if _s in ("other", "reports")
                          else "The item the ticked tallies get (or a removal): only what "
                               "fits them is offered."),
        f"ta-{_s}-apply": "Give every ticked tally the item. Tallies that can't take it "
                          "(e.g. FM on F8) are skipped and listed.",
    })
TIPS.update({"ta-other-text": "The card's entries for every ticked tally (blank: remove "
                              "the card).",
             "ta-reports-text": "The card's entries for every ticked tally (blank: remove "
                                "the card)."})
# ---------------------------------------------------------------- Modifiers / Responses
TIPS.update({
    "mod-kind": "What kind of modifier: binning (E / T / C bounds), multipliers (FM "
                "reactions; EM / TM / CM per bin), attenuators (FM thin layers), special "
                "treatments (FT configurations).",
    "mod-new": "Start a new item of this kind.",
    "mod-upload": "Upload a response table (two columns: energy and value; CSV or text) or "
                  "a deck's DE / DF cards.",
    "ed-b-axis": "The axis binned: energy (E card, MeV), time (T card, shakes = 10⁻⁸ s) or "
                 "cosine (C card, F1 / F2: the angle to the surface normal).",
    "ed-b-spacing": "Bin bounds equal in log (equal lethargy: right for energies spanning "
                    "decades), equal in value, or a list you type.",
    "ed-b-start": "Lowest bound. For energy the first bin runs from 0 up to its upper "
                  "bound; MCNP bins hold upper bounds.",
    "ed-b-stop": "Highest upper bound.",
    "ed-b-count": "Number of bins.",
    "ed-b-list": "The upper bounds, ascending (space or comma separated).",
    "ed-b-total": "Add the total bin MCNP prints after the bins (NT on the card turns it "
                  "off; for C bins T adds one).",
    "ed-m-particle": "The particle whose cross sections the reactions refer to.",
    "ed-m-const": "The constant C in FM C m R: atom density of the cell's material (C = −1: "
                  "makes F4 × σ a reaction rate per cm³) or a value of your own.",
    "ed-m-value": "The constant C (e.g. a volume to turn per-cm³ into total).",
    "ed-m-units": "Units of C, used to work out the tally's units.",
    "ed-m-reactions": "Reactions R: MCNP's special numbers (−1 total, −2 absorption, −6 "
                      "fission, −7 ν·fission …) and ENDF MT numbers (102 (n,γ), 103 (n,p) "
                      "…). Searching by name works.",
    "ed-m-op": "Combine several reactions as a product (e.g. ν × σf) or a sum (σ(n,p) + "
               "σ(n,α)).",
    "ed-a-add": "Add a layer of material between source and tally.",
    "ed-a-const": "The constant multiplying the attenuated tally.",
    "ed-m-card": "FM: constant × reactions of a material. EM / TM / CM: one multiplier "
                 "per energy / time / cosine bin of a binning (a coarse response, a unit "
                 "conversion, 1 / solid angle …).",
    "ed-m-binning": "The binning (Binning sub-tab) the values go with: the tally it is "
                    "applied to must have it (same number of bins).",
    "ed-s-on": "Tick the treatments this configuration gives a tally (FT card, §5.9.18). "
               "Only one that uses the user bins (INC, ICD, SCD, SCX, PTT, PHL, RES, TAG, "
               "FFT); SPM, FNS and LCS stand alone.",
    "ed-s-on:GEB": "GEB: Gaussian energy broadening — each score's energy is smeared with "
                    "FWHM = a + b·√(E + c·E²) (MeV), mimicking a real detector's "
                    "resolution (NaI, HPGe …) on an F8 pulse-height spectrum.",
    "ed-s-on:TMC": "TMC: time convolution — results as if the source were a square pulse "
                    "from a to b shakes instead of an instant.",
    "ed-s-on:FRV": "FRV: the reference direction (x y z) the cosine bins of an F1 / F2 "
                    "tally are measured from (default: the surface normal).",
    "ed-s-on:ICD": "ICD: one user bin per cell a detector's contributions came from "
                    "(list the cells on the FU card).",
    "ed-s-on:SCX": "SCX k: one user bin per bin of source distribution k (which energy "
                    "line, which source cell … the score came from).",
    "ed-s-on:SCD": "SCD: one user bin per source distribution listed on FU (with SDEF "
                    "… = Dn of several distributions).",
    "ed-s-on:ELC": "ELC c: electron current options for F1 — 1 scores negatively for "
                    "negative charge, 2 separates particles and antiparticles, 3 both.",
    "ed-s-on:PTT": "PTT: multigroup charged particles binned by mass (FU: masses in MeV).",
    "ed-s-on:PHL": "PHL: pulse-height light tally — F8 energy converted to light, with "
                    "anticoincidence between detector regions (§5.9.18.10).",
    "ed-s-on:CAP": "CAP: neutron coincidence capture (F8) — multiplicity counting of "
                    "captures in the listed nuclides, with gate and dead times.",
    "ed-s-on:RES": "RES: bins by the residual nucleus (heavy ion) produced: a Z range or a "
                    "list of ZAs.",
    "ed-s-on:TAG": "TAG a: tally tagging — scores binned by where / how the particle was "
                    "made (cell, reaction); a = 1, 2 or 3 sets what scatter does to a tag; "
                    "the tags go on FU.",
    "ed-s-on:LET": "LET: the E bins hold linear energy transfer (stopping power) instead "
                    "of energy.",
    "ed-s-on:ROC": "ROC nhb [m]: receiver-operator characteristic curves (detection "
                    "probability vs false alarms) for an F8 tally.",
    "ed-s-on:PDS": "PDS c: how point-detector contributions are sampled (variance "
                    "reduction for F5).",
    "ed-s-on:FFT": "FFT: first-fission tally — binned by the first fission of each "
                    "history.",
    "ed-s-on:COM": "COM t a: Compton image tally (for imaging detectors).",
    "ed-s-on:SPM": "SPM na: the scatter probability matrix (alone on the FT card).",
    "ed-s-on:MGC": "MGC fg: flux-weighted multigroup cross sections in the tally's "
                    "energy bins.",
    "ed-s-on:FNS": "FNS nt: spectra of the neutrons that induced fission (alone).",
    "ed-s-on:LCS": "LCS lo: Legendre coefficients of scatter, order lo (alone).",
    "ed-s-p": "The keyword's parameters, as the manual names them (the placeholder), "
              "e.g. GEB a b c: FWHM = a + b·√(E + c·E²) in MeV.",
    "ed-s-ranges": "INC's collision-count bins, lowest first: 0 = uncollided (came straight "
                   "from the source), 1, 2-4, 5+ … Written as FU bounds (FMESH: INC lo hi).",
    "ed-s-fu": "The user bins (FU entries) for ICD (cells), SCD (distributions), PTT "
               "(masses), TAG (tags), RES (ZAs) …",
    "ed-r-units": "Units of the response values (e.g. pSv·cm² for flux-to-dose): with an F4 "
                  "or F5 tally the result is in pSv per source particle.",
    "ed-r-particle": "The particle the response is for (offered only to tallies of it).",
    "ed-name": "Name of the item in your library (ASCII: it is written into decks as a "
               "$ comment).",
    "ed-save": "Save the item to your library.",
    "ed-discard": "Drop the edits.",
    "e722-edition": "The ASTM E722 edition you are pasting from (e.g. E722-19).",
    "e722-unit": "Energy unit of the pasted table.",
    "e722-ref": "1-MeV(Si) equivalent damage reference: 95 MeV·mb per the standard.",
    "e722-text": "Paste the standard's table: energy and displacement kerma (MeV·mb) per "
                 "row (the table is ASTM's copyright, so it isn't shipped).",
    "e722-go": "Create two responses: the Si displacement kerma and the 1-MeV(Si) "
               "equivalent fluence.",
})

# ---------------------------------------------------------------- Deterministic Solve
TIPS.update({
    "ds-mode": "Forward: flux and tallies. CADIS: the adjoint for one tally → weight windows "
               "and a biased source. FW-CADIS: uniform precision over several tallies or "
               "an FMESH.",
    "ds-tally-all": "Tick every tally that can be represented.",
    "ds-fit": "Shrink the mesh box to the cells that hold material (the outer void and "
              "graveyard aren't worth voxels).",
    "ds-sample": "Points per voxel edge used to find which cells fill a voxel (n³ points); "
                 "more resolves thin layers in voxels.",
    "ds-gn": "Neutron energy groups (equal lethargy from 20 MeV down). More groups follow "
             "resonances and spectra better, at proportional cost.",
    "ds-gth": "How many of them lie below 0.625 eV (thermal: upscatter is iterated there).",
    "ds-gp": "Photon energy groups (MODE P decks).",
    "ds-pn": "Legendre order of anisotropic scattering kept: P1 is often enough for heavy "
             "materials, P3 for light ones and photons.",
    "ds-tol": "Convergence tolerance (relative residual). 1e-3–1e-4 for weight windows; "
              "1e-6 when the response is many decades below the source.",
    "ds-extrap": "Solve again with every voxel halved and extrapolate (Richardson): removes "
                 "most of the mesh error, at ~9× the work.",
    "ds-ratio": "Weight window ratio (upper / lower bound). 5 is usual.",
    "ds-wwbins": "At most this many energy bins in the .ww file (groups with similar "
                 "importance are merged); empty: one per group.",
    "ds-sec-on": "In MODE N P decks, analyse where the photons reaching the tally are "
                 "born — by reaction, material, cell and parent neutron energy — and offer "
                 "PIKMT biasing.",
    "ds-field": "The quantity drawn on the slice: flux, importance, weight-window bounds, "
                "or (coupled problems) where secondary photons are born.",
    "ds-plane": "The slice's orientation.",
    "ds-at": "The slice's position along its axis (voxel layer).",
    "ds-sec-by": "Break the photon births down by reaction, material or cell.",
    "ds-pikmt-copy": "Write a copy of the deck with the PIKMT card (photon-production "
                     "biasing) beside the original, to compare figures of merit.",
    "ds-geom": "What the solve is done on: voxels sampled from the deck's cells, or the "
               "deck's embedded tet mesh (EMBED, tets only) as it is. On tets the box below "
               "is where the maps, FMESH tallies and weight windows go.",
    "ds-source": "Where the solve's source comes from: the deck's SDEF (positions, cells "
                 "and energy as SDEF gives them), or the Sources tab's arbitrary source — "
                 "200 000 of its particles binned by voxel and energy group. Either way the "
                 "solve takes the source as isotropic.",
    "ds-bias": "Bias the deck's own SDEF with these windows: an SB card on each of its "
               "distributions, SB ∝ SP × the mean importance of the source particles each "
               "bin makes (a built-in energy function is binned at the group bounds first). "
               "MCNP corrects every weight by SP / SB, so the answer stays unbiased; the "
               "biasing is per distribution (MCNP biases them one by one). DS distributions "
               "are left as they are. To bias position and energy jointly, use an arbitrary "
               "source (RSSA) with 'Bias by' the Deterministic Solve.",
    "ss-bias": "Bias the particles by the Deterministic Solve's importance (its last CADIS / "
               "FW-CADIS windows): a pool of the source ten times larger (up to 5 million) "
               "is drawn, particles are picked from it in proportion to weight × importance, "
               "and each gets weight mean(w·I) / I — its window's centre. Position and "
               "energy are biased together, the source itself is untouched.",
    "ds-to-vr": "Open the weight-window file in the Variance Reduction tab (to look at it "
                "and link it into the deck with WWP).",
    "ds-lo-x": "Mesh box: lower x (cm).", "ds-hi-x": "Mesh box: upper x (cm).",
    "ds-n-x": "Voxels along x.",
    "ds-lo-y": "Mesh box: lower y (cm).", "ds-hi-y": "Mesh box: upper y (cm).",
    "ds-n-y": "Voxels along y.",
    "ds-lo-z": "Mesh box: lower z (cm).", "ds-hi-z": "Mesh box: upper z (cm).",
    "ds-n-z": "Voxels along z.",
})
try:                                    # the solver options explain themselves (ordinates)
    from ..siblings import ensure_path as _ep
    _ep()
    from ordinates import options as _o
    for _k in ("self_shielding", "thermal", "quadrature", "scheme_grid", "scheme_tets",
               "solver", "accel"):
        _d = _o.OPTIONS.get(_k) or {}
        if _d.get("hint"):
            TIPS[f"ds-opt:{_k}"] = f"{_d.get('label', _k)}: {_d['hint']}"
except Exception:                       # noqa: BLE001 - no ordinates: generic texts
    pass
for _k, _t in (("self_shielding", "How resonance self-shielding is treated when group cross "
                "sections are averaged."),
               ("thermal", "How thermal scattering (below a few eV) is treated."),
               ("quadrature", "The set of directions (S_N quadrature)."),
               ("scheme_grid", "How the flux varies inside a voxel (spatial scheme)."),
               ("scheme_tets", "How the flux varies inside a tet (spatial scheme)."),
               ("solver", "The within-group iterative solver."),
               ("accel", "Acceleration of the iterations.")):
    TIPS.setdefault(f"ds-opt:{_k}", _t)

# ---------------------------------------------------------------- VR, Parameterization, Reports
TIPS.update({
    "ww-path": "A weight-window file: WWOUT (MCNP's generator), WWINP, or a .ww from the "
               "Deterministic Solve or Outputs › Weight windows. Drawn in the plotter.",
    "ww-overlay": "Draw the deck's geometry over the windows for reference.",
    "ww-open": "Open the file in the plotter (lower bounds per voxel and energy).",
    "ww-link": "Make the deck use this file: WWP:p … −1 for each particle in it (mesh-based "
               "windows read from wwinp; run with wwinp=<file>).",
    "card-on": "Whether the card is in the deck. Ticking writes it with the values below "
               "(blank fields: MCNP's defaults); unticking removes it.",
    "ph-where": "Define the placeholder in a new group, an existing group (it then varies "
                "with that group's rows), or as derived from others.",
    "ph-expr": "A derived value: an arithmetic expression of other placeholders, e.g. "
               "4/3*pi*{r}**3 for a volume.",
    "ph-define": "Define the picked placeholder as chosen.",
    "ph-undefine": "Remove its definition (the placeholder stays in the deck).",
    "grp-select": "The group whose table is shown.",
    "grp-add-row": "Add a case (a row) to the group.",
    "grp-fill-param": "The column to fill.",
    "grp-fill-spacing": "Fill linearly, logarithmically, or from a typed list.",
    "grp-fill-start": "First value.", "grp-fill-stop": "Last value.",
    "grp-fill-count": "How many values (rows).",
    "grp-fill-list": "The values, space or comma separated.",
    "grp-fill-go": "Fill the column (rows are added as needed).",
    "study-preview": "Preview one case: every other tab then shows the deck as that case "
                     "would be (the status bar says so).",
    "study-pattern": "File names of the generated decks; {name} placeholders and {case} "
                     "(the case number) are replaced.",
    "study-generate": "Write every case's deck into a zip, with manifest.csv listing each "
                      "case's values.",
    "rp-all": "Tick every table the filter shows.",
    "rp-none": "Untick every table the filter shows.",
    "rp-default": "Back to MCNP's default tables (no PRINT card).",
    "rp-every": "Print every table (PRINT with no entries) — a long OUTP.",
})

# ---------------------------------------------------------------- Run
TIPS.update({
    "run-what": "What to run: MCNP on the deck, the mesher (the Geometry tab's mesh "
                "settings) or the Deterministic Solve (its tab's settings).",
    "run-where": "On this computer, or as a job on a cluster reached over SSH.",
    "run-to-geo": "Back to the Geometry tab, to change the mesh settings.",
    "run-to-ds": "Back to the Deterministic Solve tab, to change the solve's settings.",
    "run-cmd": "The command that runs MCNP, with {mcnp} (the executable), {input} (the "
               "deck's file), {stem} (its name without extension) and {files} (wwinp=…, "
               "ssr=… for the files below). MCNP's own keywords: i= input, n= output "
               "prefix, o= outp, tasks N for threads.",
    "run-go": "Start it. Its output streams into the log; the result appears in its tab.",
    "run-stop": "Stop it (on a cluster: the scheduler's cancel command).",
    "run-sched": "The cluster's scheduler: fills in the job script and the submit / cancel "
                 "commands (all editable under Job script).",
    "run-user": "Your login on the cluster.",
    "run-host": "The cluster's login host (host, or host:port). The SSH key must already "
                "work without a password prompt.",
    "run-rfolder": "Folder on the cluster that jobs run in (each job gets its own sub-folder).",
    "run-envline": "Shell lines run before the job's command: module load, conda activate, "
                   "exports …",
    "run-python": "Python on the cluster for the mesher / solver (with ordinates, tetforge, "
                  "numpy, numba and mpi4py installed).",
    "run-ranks": "MPI ranks (processes). The solver splits directions among them; MCNP "
                 "splits histories.",
    "run-nodes": "Nodes to spread the ranks over.",
    "run-threads": "Threads per rank (OpenMP / numba).",
    "run-wall": "The job's wall-time limit (hh:mm:ss). Past it the scheduler kills the job.",
    "run-queue": "Queue / partition (blank: the cluster's default).",
    "run-account": "Account / project to charge (blank: your default).",
    "run-script": "The job script template. {name} {nodes} {ranks} {per_node} {threads} "
                  "{walltime} {queue} {account} {env} {folder} {command} {done} are filled "
                  "in; a line whose placeholder is empty is dropped. Keep the line that "
                  "writes {done}: it is how the end of the job is noticed.",
    "run-submit": "The command that submits the script (e.g. sbatch, qsub).",
    "run-jobid": "A regular expression finding the job id in the submit command's output.",
    "run-cancel": "The command that cancels a job; {jobid} is its id.",
    "run-mpi": "The MPI launcher put where {mpi} is in a command (srun, mpirun -np {ranks} …).",
    "run-pollsec": "How often to check on the job and copy its log (seconds).",
    "run-mcnp": "The MCNP executable (mcnp6 on the PATH if blank, or $MCNP_SUITE_MCNP).",
    "run-env-add": "Add an environment variable for MCNP's process.",
})

# ---------------------------------------------------------------- Outputs
TIPS.update({
    "out-path": "A run's folder or any of its files (input, OUTP, MCTAL, runtape .h5, "
                "EEOUT, PTRAC, MESHTAL): the other files of the run are found beside it.",
    "out-open": "Read the run's files.",
    "out-run": "The run to show, when the folder holds several.",
    "out-axis": "Which of the tally's bin dimensions runs along the plot's x axis (others "
                "are fixed at the bins picked).",
    "out-norm": "Plot each bin's value as it is, per unit of bin width (a spectrum per MeV), "
                "or per unit lethargy (E·dφ/dE: flat for a 1/E slowing-down spectrum).",
    "out-ylog": "Logarithmic or linear y axis.",
    "out-pert": "A PERT perturbation's result instead of the unperturbed tally.",
    "out-3d-results": "The 3-D result to draw: an FMESH from the runtape / MESHTAL, EEOUT "
                      "(unstructured mesh), or PTRAC tracks.",
    "out-3d-geo": "The geometry drawn with the results: the run's deck, the editor's, "
                  "another file, or none.",
    "out-3d-file": "Path of the deck (CSG) or UM .h5 to draw as geometry.",
    "out-3d-to-editor": "Open this run's deck in the editor.",
    "rx-power": "The reactor's thermal power. Tallies (per source neutron) × the source "
                "rate S = P ν̄ / (Q keff) give per-second values.",
    "rx-power-unit": "Unit of the power.",
    "rx-mode": "Show tallies per source neutron (MCNP's normalisation) or per second at "
               "this power.",
    "rx-add": "Add the tallies the buckling needs (core flux and reaction rates by group) "
              "to the deck in the editor; run again to fill this section.",
    "rx-shape": "The core's shape for the geometric buckling B²_g (cylinder: (2.405/R)² + "
                "(π/H)², sizes extrapolated by d = 2.1312·D).",
    "rx-d1": "First size of the core shape (cm).",
    "rx-d2": "Second size of the core shape (cm).",
    "rx-d3": "Third size of the core shape (cm).",
    "wwg-groups": "One window for all energies, or one per energy / time group of the FMESH.",
    "wwg-power": "w ∝ φ^p: p = 1 follows the flux fully; below 1 flattens the windows "
                 "(fewer splits; safer on a first iteration).",
    "wwg-err": "Voxels whose flux has a relative error above this get no window (their "
               "flux isn't known well enough).",
    "wwg-norm": "Where the windows are normalised: at the source (so source particles start "
                "inside their window) or at the flux maximum.",
    "wwg-holes": "Voxels without a window: play the analogue game there, fill them from "
                 "their neighbours, or keep the previous iteration's windows.",
    "wwg-prev": "The previous iteration's window file, for filling holes.",
    "wwg-ratio": "Cap the ratio between neighbouring voxels' bounds (raise the lower one): "
                 "avoids huge splitting at sharp flux gradients.",
    "wwg-scale": "Multiplies every bound.",
    "wwg-out": "The .ww file to write.",
    "wwg-go": "Generate the windows; the file opens in the plotter.",
    "wwg-to-vr": "Open the new file in Variance Reduction to link it into the deck.",
})

# ---------------------------------------------------------------- the 3-D viewers (mcnpviz)
for _p, _what in (("ov", "results"), ("vw", "weight windows")):
    TIPS.update({
        f"{_p}-path": "Results file: runtape (FMESH), EEOUT or PTRAC .h5.",
        f"{_p}-deck": "Geometry drawn for reference: an input deck (CSG) or UM .h5.",
        f"{_p}-open": "Open the files.",
        f"{_p}-export": f"Save the view ({_what} and geometry) as a standalone HTML file "
                        "that opens in any browser.",
        f"{_p}-render": "Draw the reference geometry as meshes, or ray traced (exact, fast "
                        "for big lattices).",
        f"{_p}-geostyle": "Geometry over results: faint (see-through outlines) or solid "
                          "(hide cells in the legend to see inside).",
        f"{_p}-result": f"Which {_what} to draw.",
        f"{_p}-energy": "Energy (or time) bin shown; 'total' sums them.",
        f"{_p}-draw": "Colour the voxels / cells, or draw the values as a translucent "
                      "volume (fog).",
        f"{_p}-fog": "Fog density: left more transparent, right more opaque.",
        f"{_p}-thr": "Voxels whose relative error exceeds this are drawn grey: values not "
                     "to trust yet.",
        f"{_p}-scale": "Logarithmic or linear colour scale.",
        f"{_p}-vmin": "Bottom of the colour range (blank: automatic).",
        f"{_p}-vmax": "Top of the colour range (blank: automatic).",
        f"{_p}-colorby": "Colour tracks by particle type or by energy.",
        f"{_p}-hist": "How many histories' tracks to draw.",
        f"{_p}-cmap": "Colour map.",
        f"{_p}-play": "Animate through the energy / time bins.",
        f"{_p}-frame": "The bin shown (drag to step through them).",
        f"{_p}-notes-head": "Notes about the files read (what was found, assumptions).",
        f"{_p}-p1-f": "Where cut plane 1 sits across the model (drag).",
        f"{_p}-p2-f": "Where cut plane 2 sits across the model (drag).",
        f"{_p}-p3-f": "Where cut plane 3 sits across the model (drag).",
    })

# =============================================================================== table columns
_RHO = ("Density as on a cell card: negative = g/cm³, positive = atoms per barn·cm "
        "(10²⁴ atoms/cm³).")
COLUMNS = {
    "geo-parts": {"name": "The CAD part (its name in the file).",
                  "volume": "The part's volume (cm³) from the CAD solid or its triangles.",
                  "mat": "Material number m (an M card of the deck) for the part's cells; "
                         "0 or blank: void.",
                  "density": _RHO},
    "geo-mesh-parts": {"name": "The CAD part.",
                       "mesh": "Whether the part is meshed (no: left out of the mesh).",
                       "size": "Largest tet edge inside the part (cm); blank: all parts' "
                               "value.",
                       "surface": "Tet edge size on the part's surface (cm).",
                       "curv": "Curvature refinement: max angle (degrees) a surface edge may "
                               "turn — smaller follows curves more closely.",
                       "across": "Minimum number of tets across the part's thinnest "
                                 "dimension."},
    "rg-pin-rows": {"r": "Outer radius of this ring (cm); the last row has none: it fills "
                         "the rest of the element.",
                    "name": "What the region is (fuel, gap, clad, coolant …): written as "
                            "the cell's $ comment, to find it in Materials › Cell "
                            "assignments."},
    "rg-zones": {"zone": "Zone number, bottom first.", "lo": "Bottom of the zone (cm).",
                 "hi": "Top of the zone (cm). Type a value to move the plane; on the top "
                       "zone, a higher value adds a zone.",
                 "T": "The zone's temperature (K); blank: as built. Its materials are "
                      "written again at T by stochastic mixing: each nuclide listed at the "
                      "two library temperatures around T, its fraction split linearly in "
                      "√T (Conlin, Brown & Mosteller, LA-UR-05-6225; the manual's MT0 card, "
                      "§5.6.2.4). TMP = kT goes on the zone's cells (free-gas thermal "
                      "motion). Typing it on one zone sets every ticked zone too.",
                 "swaps": "What the zone holds: as built, or its materials at its "
                          "temperature (or swaps written by hand)."},
    "vol-table": {"id": "Cell number.",
                  "what": "Material and density, universe and $ comment of the cell.",
                  "vol": "VOL for the cell (cm³) — type to set; blank: MCNP computes it "
                         "(when it can).",
                  "est": "Sampled volume of the cell (≥: the cell reaches the sampling box "
                         "and may continue past it).",
                  "sigma": "Standard deviation of the estimate (falls as 1/√points).",
                  "check": "VOL against the estimate: difference in % and in standard "
                           "deviations; red past 3σ — a VOL to check."},
    "area-table": {"id": "Surface number.", "type": "Surface type (mnemonic).",
                   "area": "AREA (cm²) for F2 tallies on this surface; blank: computed.",
                   "comment": "The surface's $ comment."},
    "chk-table": {"title": "What is wrong: cells that overlap, or a place in no cell, "
                           "and in which universe (inside a fill).",
                  "volume": "Its volume: estimated from the length of line inside it, "
                            "then the full check's (within about 1 %).",
                  "thin": "The shortest piece of line found inside it: about how thin "
                          "it is (found by the full check only: the smallest side of the "
                          "box around what it found).",
                  "by": "Which check found it: the lines (how many crossed it), the full "
                        "check only (the lines missed it), or both.",
                  "where": "A point inside it (the middle of the longest piece)."},
    "hl-table": {"sw": "Its colour in the plotter.",
                 "text": "The region: a macrobody (RPP −5 5 −5 5 0 20, SPH 0 0 10 3 …) or a "
                         "cell's geometry over the deck's surfaces and cells (−20 21, "
                         "(−4 : 5) #2).",
                 "vol": "Its volume inside the deck's bounds (cm³), or why it can't be "
                        "drawn."},
    "bc-table": {"id": "Surface number (with * or + on the card for a boundary).",
                 "type": "Surface type (mnemonic).",
                 "boundary": "What a particle does there: none (leaves), specular (*), "
                             "white (+), periodic (with surface …).",
                 "bounds": "Zero-importance cells it bounds (the outside world).",
                 "comment": "The surface's $ comment."},
    "lib-list": {"name": "Material name (yours in italics, editable in place). Tick rows to "
                         "duplicate, delete or add them; click one to see it.",
                 "rho": "Density (g/cm³)."},
    "lib-comp": {"nuclide": "Element, with its isotopes indented under it. Your own "
                            "material: type a nuclide in the empty last row to add it.",
                 "zaid": "ZAID: Z×1000 + A (e.g. 92235); A = 0 for a natural element.",
                 "w": "Weight fraction.", "a": "Atom fraction."},
    "da-parts": {"nuclide": "Nuclide (click the chart, or type one in the empty last "
                            "row).", "f": "Its fraction."},
    "da-cellparts": {"cell": "The cell (its rows follow).", "mat": "Its material.",
                     "nuclide": "A nuclide of the material (a natural element as written).",
                     "atom": "Its share of the material's atoms (%).",
                     "zaid": "As written on the M card.", "hl": "Half-life."},
    "da-modes": {"nuclide": "The ticked nuclide.", "jp": "Spin and parity.",
                 "hl": "Half-life.",
                 "e_l": "Mean energy (MeV) per decay carried by light particles (β, e⁻).",
                 "e_g": "Mean energy (MeV) per decay carried by photons (γ, x-rays).",
                 "e_h": "Mean energy (MeV) per decay carried by heavy particles (α, recoil).",
                 "mode": "Decay mode (β-, β+ & EC, α, IT, SF, and delayed n / p).",
                 "br": "Share of the decays that go this way (%).",
                 "daughter": "What it decays into (SF: fission products).",
                 "q": "Energy released by this mode (ENDF/B-VIII.0)."},
    "da-rx": {"target": "The ticked nuclide.",
              "reaction": "The neutron reaction (MT of ENDF / MCNP).",
              "product": "The residual nucleus (ground state).",
              "q": "Q value: positive releases energy, negative needs it.",
              "threshold": "The lowest neutron energy (lab) at which it can happen.",
              "hl": "The product's half-life.",
              "isomers": "ENDF's isomeric branching of the product, or that ENDF has none "
                         "(all to the ground state) though an isomer exists.",
              "s_th": "σ at 0.0253 eV from the loaded table.",
              "s_14": "σ at 14 MeV from the loaded table."},
    "da-levels-table": {"name": "The state (m, n: isomers).",
                        "e": "Excitation energy above the ground state.",
                        "jp": "Spin and parity.", "hl": "Half-life.",
                        "modes": "How it decays and the branchings."},
    "da-yield-table": {"fis": "The fissioning nuclide.", "product": "Fission product.",
                       "A": "Mass number.",
                       **{f"y{k}": "Yield (% per fission) at this incident energy "
                                   "(interp.: interpolated)." for k in range(12)}},
    "mat-list": {"card": "The M card. Tick one to see it here and assign it to cells "
                         "below.",
                 "label": "The material's name: its $ comment on the M card (edit it here).",
                 "used": "Density of the cells using it (g/cm³ or atoms/b·cm); several "
                         "values: used at several densities.",
                 "sab": "S(α,β) tables on its MT card (thermal scattering of bound atoms)."},
    "iso-table": {"label": "Nuclide (natural elements expanded for reference).",
                  "on_card": "The entry as written on the M card (ZAID[.suffix]).",
                  "atom_pct": "Atom percent in the material.",
                  "wt_pct": "Weight percent in the material.",
                  "pick": "The neutron table MCNP will load: a suffix on the card wins, then "
                          "NLIB on the M card, then M0, then the xsdir's first match.",
                  "ptable": "The photon table (per element: set with PLIB on the M card)."},
    "xs-libs": {"label": "Particle family of the library.",
                "kw": "The M-card keyword (PLIB=, ELIB=, PNLIB=, …).",
                "pick": "The library suffix used for every nuclide of that family."},
    "ca-table": {"cell": "Cell number. Filter: 3, 1-20, 1, 4 or > 10.",
                 "kind": "Ordinary cell, unstructured-mesh pseudo-cell, LIKE n BUT, or a "
                         "filled cell. Filter: any of the kinds typed (comma-separated).",
                 "material": "Its material (M card), or void. Filter: M1, void (any of "
                             "them), or a part of a name.", "density": _RHO,
                 "universe": "Universe it belongs to (0: the real world). Filter: as Cell.",
                 "surfaces": "Surfaces its geometry uses. Filter: 5 12 shows the cells "
                             "using both.",
                 "comment": "Its $ comment (editable)."},
    "act-dneb": {"w": "The bin's sampling weight (never 0).",
                 "e": "The bin's upper energy (MeV); it starts at the last bin's."},
    "act-dgeb": {"w": "The bin's sampling weight (never 0).",
                 "e": "The bin's upper energy (MeV); it starts at the last bin's."},
    "burn-mats": {"name": "A material of the deck.",
                  "role": "burned: transmuted and counted for the power (MAT +m); heating "
                          "only: counted, not transmuted (MAT −m); —: not in the burn.",
                  "matvol": "MATVOL: total volume (cm³) of every cell with this material — "
                            "needed for repeated structures; one per listed material or "
                            "none."},
    "burn-steps": {"step": "Time step number.", "days": "TIME: length of the step (days).",
                   "pfrac": "PFRAC: fraction of POWER during the step (0: decay only).",
                   "at": "When the step ends (days from the start)."},
    "dl-list": {"name": "Distribution (Dn in the deck, or a library recipe in italics).",
                "type": "What it holds: histogram, density, discrete, function …",
                "used": "Which SDEF variable uses it."},
    "dl-values": {"i": "Row.", "si": "SI: a value (bin bound, density point or discrete "
                                     "value).",
                  "sp": "SP: its probability (or density).", "sb": "SB: its biased "
                                                                   "probability.",
                  # (a decay source's spectra, when one is picked)
                  "particle": "The particle of this spectrum.",
                  "label": "The spectrum: lines, a continuum, a histogram or a Watt "
                           "spectrum.",
                  "rate": "Particles per second in it (its share of PAR's probabilities)."},
    "dl-sp-params": {"name": "Parameter of the equation.", "value": "Its value."},
    "dl-sb-params": {"name": "Parameter of the bias equation.", "value": "Its value."},
    "bt-dep-hist": {"kind": "Irradiate (the source on, or the reactor at power) or cool "
                            "(off: decay only).",
                    "time": "How long the period lasts.",
                    "unit": "Unit of the duration.",
                    "level": "Irradiation: the source strength or power as a multiple of the "
                             "one above (1: as given; 0.5: half)."},
    "bt-dep-steps": {"k": "Step number: MCNP runs once per irradiation step.",
                     "period": "The history's period it is in (cool: no transport, no run).",
                     "k_sn": "KCODE: the S_N k-eigenvalue at the step's start.",
                     "k_mc": "KCODE: MCNP's k of the step's run (once transmuted with it).",
                     "start": "When the step starts.", "length": "How long it is.",
                     "error": "The S_N estimate of the step's error when the start rates "
                              "are held over it (what an MCNP step does).",
                     "by": "The cell and nuclide with that error: what keeps the step "
                           "short.",
                     "flux": "The largest change of a cell's flux over the step (S_N)."},
    "bt-top": {"nuclide": "The emitting nuclide.",
               "rate": "Particles per second it emits in the window at At.",
               "share": "Its share of all the particles in the window.",
               "hl": "Its half-life.",
               "from": "The starting nuclides its atoms came from (shares of its rate)."},
    "tally-table": {"tally": "Tally number and particle (Fn:p). Tick In deck to keep it in "
                             "the deck; unticked tallies are kept as comments.",
                    "on": "Cells / surfaces (bins) tallied — editable.",
                    "names": "Their $ comments.",
                    "units": "What the tally's numbers mean, from its type, FM, DE/DF and "
                             "the * (energy) prefix — per source particle.",
                    "star": "*F: energy-weighted tally (MeV instead of particles).",
                    "tr": "FMESH only: the transformation (a TR card of the deck) the "
                          "mesh is moved / turned by (TR= on the FMESH card). F tallies "
                          "take none. TR cards: Geometry › Transformations."},
    "ta-*": {"tally": "Tally number and particle.",
                    "energy": "Energy bins (E card; FMESH: EMESH).",
                    "time": "Time bins (T card; FMESH: TMESH).",
                    "cosine": "Cosine bins (C card, F1 / F2).",
                    "multiplier": "FM multiplier: C × reactions of a material.",
                    "em": "EM: one multiplier per energy bin, e.g. a coarse response function or "
                "unit conversion per bin.",
                    "tm": "TM: one multiplier per time bin.",
                    "cm": "CM: one multiplier per cosine bin (F1 / F2), e.g. 1/(bin solid angle) "
                "for an angular flux per steradian.",
                    "attenuator": "FM attenuator: thin layers between source and tally.",
                    "special": "Special treatments (FT, and FU for those that bin): a named "
                               "configuration.",
                    "FS": "FS: surfaces that cut the tally's cells or surfaces into segments; the "
                "sign picks the side. Each tally bin is split into the parts on each side "
                "(plus a remainder). T adds a total, C makes them cumulative.",
                    "SD": "SD: segment divisors — what each bin is divided by instead of MCNP's "
                "own volume or area (one entry per cell / surface bin and segment). 1 gives "
                "the un-normalised total (e.g. flux × volume).",
                    "SF": "SF: surface flagging — scores of tracks that crossed these surfaces go "
                "into separate bins.",
                    "CF": "CF: cell flagging — scores of tracks that have been through these cells "
                "since leaving the source go into separate (flagged) bins. 'How much came "
                "via the shield?'",
                    "response": "DE/DF response (dose or detector function).",
                    "units": "What the tally's numbers mean — per source particle."},
    "ta-reports": {"tally": "Tally number and particle.",
                    "FQ": "FQ: the order of the printed tables — letters of F (cells / surfaces), D "
                "(direct / flagged), U (user), S (segment), M (multiplier), C (cosine), E "
                "(energy), T (time). The last two are each table's rows and columns.",
                    "TF": "TF: which bin the 10 statistical checks and the fluctuation chart follow "
                "(index per f d u s m c e t; J = default, the total / last bin)."},
    "ed-m-values": {"i": "Bin.", "x": "The bin's upper bound.",
                    "y": "The multiplier for that bin."},
    "mod-list": {"name": "Library item (yours in italics). Click one for its details.",
                 "a": "What it holds (hover a special configuration or a formula for what "
                      "each part is).",
                 "b": "What it holds.",
                 "c": "Multipliers: what an FM multiplier multiplies a tally by (its units); "
                      "EM / TM / CM: a value per bin."},
    "mod-def": {"i": "Row.", "x": "Value."},
    "ed-a-layers": {"material": "Layer material (a library material or an M card).",
                    "thickness": "Thickness (cm).", "density": "Density (g/cm³).",
                    "px": "Areal density ρ·t (g/cm²) written on the FM card."},
    "mode-table": {"symbol": "MCNP's particle symbol (Table 4.3), as written on MODE and "
                             "after ':' on cards.",
                   "name": "The particle.", "ipt": "MCNP's internal particle number.",
                   "mass": "Rest mass (MeV).",
                   "cut": "Default energy cut-off (MeV): below it the particle is killed."},
    "ds-tallies": {"tally": "Tally.", "on": "What it tallies.",
                   "why": "Whether the solve can represent it, and if not why."},
    "ds-table": {"tally": "Tally.", "kind": "Its type.",
                 "value": "The deterministic estimate per source particle.",
                 "error": "Discretisation error estimate (with Extrapolate)."},
    "ds-sec-table": {"what": "Where the photons are born (reaction, material or cell).",
                     "share": "Its share of the tally's photon response.",
                     "pmt": "PIKMT weight for the reaction (≤ 1: sampled less often)."},
    "ph-table": {"label": "Placeholder name ({name} in the deck).",
                 "lines": "Deck lines it appears on.",
                 "defined": "How its values are defined (group, derived), or ⚠ undefined."},
    "rp-table": {"n": "OUTP table number.",
                 "kind": "Basic (always printed), default (printed unless excluded) or "
                         "optional (printed when asked for).",
                 "table": "What the table holds."},
    "run-files": {"what": "Why the run needs the file (the deck, an EMBED mesh, a weight-"
                          "window file, a source file …).",
                  "file": "Its path.", "here": "✓ found / ✕ missing."},
    "run-env": {"name": "Environment variable name.",
                "value": "Its value ($VAR is expanded)."},
    "out-checks": {"label": "One of MCNP's ten statistical checks of the tally's TFC bin "
                             "(hover a check for how it was judged).",
                   "desired": "What MCNP wants for a reliable confidence interval.",
                   "observed": "What this run shows.",
                   "mark": "✓ passed · ✕ missed · – can't be told from the files read "
                           "(VOV and the PDF slope are only in OUTP)."},
    "out-tallies": {"tally": "Tally number and particle.", "kind": "Tally type.",
                    "bins": "Number of bins.", "value": "Total (or only) bin value, per "
                                                       "source particle.",
                    "err": "Relative error R = σ/mean of that value (< 0.1 is reliable; "
                           "< 0.05 for point detectors)."},
    "wwg-src": {"tally": "FMESH tally.", "particle": "Its particle.",
                "mesh": "Mesh size (voxels).", "groups": "Energy / time groups.",
                "scored": "Fraction of voxels with a score.",
                "file": "File it was read from."},
    "wwg-stats": {"particle": "Particle.", "group": "Energy / time group.",
                  "coverage": "Fraction of voxels with a window.",
                  "filled": "Voxels filled from neighbours / previous file.",
                  "range": "Smallest and largest lower bounds.",
                  "decades": "Decades the bounds span (many = deep penetration).",
                  "ratio": "Largest ratio between neighbouring bounds.",
                  "source": "Lower bound at the source point: with 'normalise at "
                            "source', source particles are born inside their window."},
}
# the tables of what applies to each tally (tabs/tally_assign.py): one text per column,
# shared by the tables that have it
_TALLY_COLUMNS = COLUMNS.pop("ta-*")
for _s, _cols in (("binning", ("energy", "time", "cosine")),
                  ("multiplier", ("multiplier", "em", "tm", "cm", "units")),
                  ("attenuator", ("attenuator", "units")), ("special", ("special",)),
                  ("other", ("FS", "SD", "SF", "CF")), ("response", ("response", "units"))):
    COLUMNS[f"ta-{_s}"] = {"tally": _TALLY_COLUMNS["tally"],
                           **{c: _TALLY_COLUMNS[c] for c in _cols}}

# ---------------------------------------------------------------- late additions
# The fold-out summaries (title text → what is inside).
SUMMARIES = {
    "Cut planes": "Slice the 3-D view with up to three planes to see inside the geometry. "
                  "A cut only hides what is in front of it; the deck is unchanged.",
    "Conversion options": "How a CAD body is turned into MCNP surfaces and cells "
                          "(cadcsg): tolerances, what to do with surfaces MCNP has no "
                          "card for, and how cells are split.",
    "Surface areas (AREA)": "AREA gives MCNP a surface's area when it cannot compute it "
                            "(surface tallies F2 divide by area). Only needed for "
                            "surfaces MCNP reports as having zero or unknown area.",
    "Export the deck's cells as STEP": "Write the deck's cells as CAD solids (STEP), e.g. to "
                                       "check the model in a CAD program or to mesh it.",
    "Unstructured mesh (tetforge)": "Mesh CAD solids into tetrahedra (tetforge) for MCNP's "
                                    "unstructured-mesh geometry (EMBED / an Abaqus .inp). "
                                    "Finer meshes follow curved surfaces better but cost "
                                    "memory and tracking time.",
    "More options": "Mesh quality and size controls; the defaults suit most models.",
    "Source": "Where the library's compositions come from (reference, version).",
    "FT keywords": "FT (special treatments) changes how a tally scores: GEB Gaussian "
                   "energy broadening, TAG, PHL, CAP, ELC … Each keyword is explained on "
                   "hover.",
    "ASTM E722 silicon damage (from your copy of the standard)":
        "The 1-MeV-equivalent neutron damage function for silicon (ASTM E722) as a DE/DF "
        "dose function. The standard is copyrighted: paste its table from your copy.",
    "Fill a column": "Set many rows of one column at once: a constant, a linear ramp, or "
                     "a list of values.",
    "Job script and scheduler commands": "The batch script the run is submitted with "
                                         "(Slurm / PBS / LSF): resources, modules and the "
                                         "MCNP command line. Edit it before submitting.",
    "Values": "The tally's bins and values as numbers (value and relative error).",
}

# Help for catalog fields the card specs leave bare ("CARD.field", then "field").
FIELDS = {
    # PHYS (shared names first)
    "emax": "Upper energy limit for this particle's tables (MeV). Particles above it are "
            "not tracked properly; keep it at or above the highest source energy.",
    "PHYS.coilf": "Light-ion recoil and NCIA (neutron capture ion algorithm): makes ions "
                  "from neutron collisions so they can be tracked or tallied.",
    "PHYS.ngam": "Make secondary photons from neutron collisions (1) or not (0). Needed "
                 "with MODE N P for neutron-induced gammas.",
    "i_int_model": "How nuclear interactions above the tables are handled: physics "
                   "models, or none (the particle is only slowed down).",
    "i_els_model": "Nuclear elastic scattering above the tables: on (model) or off.",
    "emcpf": "Below this energy (MeV) detailed photon physics (form factors, Compton "
             "profiles, fluorescence) is used; above it, simple physics.",
    "ides": "Turn off the production of electrons by photons (or photons by electrons). "
            "Electrons are still banked locally (thick-target bremsstrahlung) if 0.",
    "nocoh": "Coherent (Rayleigh) scattering on (0) or off (1). Small effect except at "
             "low energies.",
    "ispn": "Photonuclear reactions: off, analog, or biased. Needs photonuclear tables "
            "(…u) for the materials.",
    "nodop": "Doppler broadening of Compton-scattered photon energy (on 0, off 1).",
    "fism": "How photofission secondaries are sampled.",
    "iphot": "Electron-induced photons on or off.",
    "ibad": "Bremsstrahlung angular distribution: full sampling or the simpler "
            "approximation.",
    "istrg": "Energy straggling: Landau / Vavilov sampling or the expected-value (CSDA) "
             "energy loss.",
    "bnum": "Bremsstrahlung photons per electron substep, × this. 0 turns off "
            "bremsstrahlung production; > 1 biases toward more, lower-weight photons.",
    "xnum": "Electron-induced x-rays, × this (0 off).",
    "rnok": "Knock-on electrons, × this (0 off).",
    "enum": "Photon-induced secondary electrons, × this (0 off).",
    "numb": "Produce bremsstrahlung on every electron substep (1) rather than only "
            "sampled ones.",
    "i_mcs_model": "Multiple Coulomb scattering model (Goudsmit-Saunderson, FNAL, …).",
    "mode_electron_elastic": "Electron elastic scattering: condensed history, or "
                             "single-event below the boundary energy.",
    "electron_method_boundary": "Below this energy (MeV) electrons are tracked event by "
                                "event (single-event); above it, condensed history.",
    "ckvnum": "Cerenkov photons produced, × this (0 off).",
    "ean": "Below this energy (MeV) proton transport is analog.",
    "tabl": "Use tables below this energy and models above (MeV); -1: use tables up to "
            "their top energy.",
    "recl": "Light-ion recoil from proton collisions (fraction made).",
    "efac": "Spacing of the stopping-power energy grid (smaller: finer, slower).",
    "drp": "Delta-ray (knock-on) production cutoff (MeV).",
    "xmunum": "Muonic x-rays from μ⁻ capture on or off.",
    "xmugam": "Gamma rays after μ⁻ capture on or off.",
    # CUT
    "CUT.t": "Particles older than this (shakes, 1 sh = 10 ns) are killed. Use it for "
             "time-dependent problems; otherwise leave blank.",
    "CUT.e": "Particles below this energy (MeV) are killed. Raising it speeds runs that "
             "don't care about low energies; never above energies you tally.",
    "CUT.wc1": "Weight cutoff: below this, Russian roulette is played (survivors go to "
               "wc1 weight). Negative: relative to the source weight.",
    "CUT.wc2": "Weight particles are restored to when they survive roulette. Negative: "
               "relative to the source weight.",
    "CUT.swtm": "Minimum source weight; with weight windows, MCNP picks a suitable "
                "value when blank.",
    # TMP etc.
    "TMP.values": "The temperature of each cell's material as kT (MeV): 2.53e-8 MeV ≈ "
                  "293.6 K. Free-gas thermal motion uses it; cross-section tables must "
                  "still match (or use makxsf / on-the-fly broadening).",
    "THTME.values": "Times (shakes) at which TMP temperatures apply; MCNP interpolates "
                    "between them.",
    "DBRC.ENDF": "ENDF version of the 0 K elastic data used for DBRC.",
    "DBRC.EMAX": "Apply DBRC below this energy (MeV), where resonance up-scattering "
                 "matters (heavy nuclides, epithermal).",
    "TOTNU.value": "Blank / omitted: total ν (prompt + delayed) for fission. NO: prompt "
                   "ν only. KCODE problems normally use total ν.",
    # ACT
    "ACT.FISSION": "Which delayed particles are made from fission: none, n, p, or both.",
    "ACT.NONFISS": "Delayed particles from non-fission reactions (activation).",
    "ACT.DN": "Source of delayed-neutron data: model, library, both, or prompt.",
    "ACT.DG": "Delayed-gamma emission: none, line (discrete lines, CINDER data), or "
              "multigroup.",
    "ACT.THRESH": "Keep the strongest lines up to this fraction of the total intensity.",
    "ACT.DNBIAS": "Delayed neutrons emitted per event (biasing; weights adjust).",
    "ACT.NAP": "How many activation products are printed.",
    "ACT.PECUT": "Delayed gammas below this energy (MeV) are dropped.",
    "ACT.HLCUT": "Nuclides with half-lives below this (s) are treated as prompt.",
    "ACT.SAMPLE": "Sampling of delayed particles: analog or correlated.",
    "MPHYS.toggle": "Physics models above the tables (MPHYS ON) — needed for high-energy "
                    "particles beyond the data.",
    # LCB / LCA (model energies)
    "LCB.flenb1": "Nucleons: use Bertini below this (MeV), CEM / INCL above (with "
                  "flenb2, the blending range).",
    "LCB.flenb2": "Nucleons: the upper end of the Bertini / CEM blending range (MeV).",
    "LCB.flenb3": "Nucleons: below this (MeV) ISABEL / Bertini, above LAQGSM.",
    "LCB.flenb4": "Nucleons: upper end of the LAQGSM transition (MeV).",
    "LCB.flenb5": "Pions: Bertini / LAQGSM transition starts (MeV).",
    "LCB.flenb6": "Pions: Bertini / LAQGSM transition ends (MeV).",
    "LCB.ctofe": "Cascade particles below this escape energy (MeV) are not followed by "
                 "the INC model.",
    "LCB.flim0": "Maximum correction allowed for mass-energy balancing in the cascade.",
    # VAR / weight windows
    "VAR.RR": "Russian roulette in weight windows on (default) or off.",
    "WWP.wupn": "Upper window bound = this × lower bound. Particles above it are split.",
    "WWP.wsurvn": "Survival weight after roulette = this × lower bound "
                  "(between 1 and wupn).",
    "WWP.mxspln": "At most this many splits (or 1 in this roulette) per window check.",
    "WWP.mwhere": "Check windows at collisions (1), surfaces (−1) or both (0).",
    "WWP.switchn": "Lower bounds from WWN cards (0), the cell importances (> 0, scaled), "
                   "or a WWINP file (−1).",
    "WWP.mtime": "1 if the WWE card holds times, 0 if energies.",
    "WWP.wnorm": "Scales every lower bound (raise to suppress splitting overall).",
    "WWP.etsplt": "Split / roulette when crossing energy or time windows too.",
    "WWP.wu": "Lower bounds above this are capped.",
    "WWP.nmfp": "With a mesh, check the window every this many mean free paths.",
    "WWE.values": "Upper energy bounds of the weight-window groups (MeV).",
    "WWT.values": "Upper time bounds of the weight-window groups (shakes).",
    "WWG.it": "The tally whose relative error the generated windows should minimize.",
    "WWG.ic": "Cell whose source weight sets the window level; 0 generates on the "
              "MESH grid instead of cells.",
    "WWG.wg": "Lower bound of the reference cell; 0: half the average source weight.",
    "WWG.ie": "1 if WWGE holds times (WWGT), 0 if energies.",
    "WWGE.values": "Energy groups of the generated windows (MeV); blank: 10 groups.",
    "WWGT.values": "Time groups of the generated windows (shakes).",
    "MESH.GEOM": "Mesh geometry: rectangular (XYZ) or cylindrical (CYL).",
    "MESH.ORIGIN": "Bottom-left-back corner (XYZ) or base centre (CYL) of the mesh.",
    "MESH.AXS": "CYL: direction of the cylinder axis.",
    "MESH.VEC": "CYL: direction θ = 0 is measured from.",
    "MESH.IMESH": "Coarse mesh boundaries on the first axis (x, or r).",
    "MESH.IINTS": "Fine intervals in each coarse mesh on the first axis.",
    "MESH.JMESH": "Coarse mesh boundaries on the second axis (y, or z).",
    "MESH.JINTS": "Fine intervals in each coarse mesh on the second axis.",
    "MESH.KMESH": "Coarse mesh boundaries on the third axis (z, or θ in revolutions).",
    "MESH.KINTS": "Fine intervals in each coarse mesh on the third axis.",
    "TSPLT.values": "Pairs of (split ratio, time): particles crossing each time are "
                    "split (r > 1) or rouletted (r < 1).",
    "VECT.values": "Named vectors (Vm x y z) used by EXT cards for the exponential "
                   "transform direction.",
    "DXT.values": "DXTRAN spheres: centre x y z, inner and outer radius; then the weight "
                  "cutoffs inside them. Particles are sent to the sphere deterministically "
                  "— useful for small, distant detectors.",
    "DD.values": "Detector diagnostics: k (roulette threshold for contributions) and m "
                 "(how many big contributions to print) for each point detector.",
    "BBREM.values": "Bremsstrahlung energy-spectrum biasing factors for the listed "
                    "materials.",
    "PIKMT.values": "Bias photon production toward the listed reactions (target, mt, "
                    "weight factor).",
    "SPABI.values": "Bias secondary particles of type P2 by energy (bins and factors).",
    # Reports
    "PRDMP.ndp": "Print tallies every this many histories (KCODE: cycles).",
    "PRDMP.ndm": "Dump to RUNTPE every this many histories (allows a restart).",
    "PRDMP.mct": "Write a MCTAL file (1) — tallies in a machine-readable form.",
    "PRDMP.ndmp": "Keep at most this many dumps in the RUNTPE (it grows otherwise).",
    "PRDMP.dmmp": "Rendezvous for parallel runs every this many histories.",
    "PTRAC.FILE": "PTRAC file format: binary, ASCII, or HDF5 (smallest, best tooling).",
    "PTRAC.MEPH": "At most this many events written per history.",
    "PTRAC.FLUSHNPS": "HDF5: write to disk every this many histories.",
    "PTRAC.MAX": "Stop writing after this many events (not for HDF5). PTRAC files grow "
                 "fast: keep it small.",
    "PTRAC.WRITE": "POS: positions only; ALL: also direction, energy, weight, time.",
    "TALNP.values": "Tallies whose bin-by-bin printout is suppressed (blank: all). The "
                    "summaries and MCTAL still have them.",
    "RAND.GEN": "Random generator: 1 the 48-bit LCG (default), 2–4 the 63-bit ones "
                "(longer period, use for very long runs).",
    "LOST.lost1": "Stop the run after this many lost particles. Lost particles mean a "
                  "geometry error (gap / overlap): fix the geometry, don't raise this.",
    "LOST.lost2": "Print debug information for this many lost particles.",
    "TROPT.MCSCAT": "Multiple Coulomb scattering method for charged particles.",
    "TROPT.ELOSS": "Energy loss: with straggling, or the continuous-slowing-down "
                   "approximation, or off.",
    "TROPT.NREACT": "Nuclear reactions of charged particles on, off, or attenuation only.",
    "TROPT.NESCAT": "Nuclear elastic scattering on or off.",
}

FIELDS.update({
    "SDEF.CEL": "Starting cell. Blank: found from the position. With a volume source "
                "sampled in a box, points outside this cell are rejected.",
    "SDEF.SUR": "Starting surface (a surface source); 0: a volume / point source.",
    "SDEF.TME": "Starting time (shakes, 1 sh = 10 ns).",
    "SDEF.NRM": "For a surface source, which side of the surface particles head into.",
    "SDEF.AXS": "Reference axis for RAD / EXT (cylindrical or spherical sampling).",
    "SDEF.X": "x of the starting position (cm), or a distribution Dn.",
    "SDEF.Y": "y of the starting position (cm), or a distribution Dn.",
    "SDEF.Z": "z of the starting position (cm), or a distribution Dn.",
    "SDEF.CCC": "Cookie-cutter cell: points outside it are rejected (not counted).",
    "SDEF.WGT": "Weight of each source particle. Tallies are per unit of this weight: "
                "set it to the source strength to get absolute results.",
    "SDEF.EFF": "Stop if fewer than this fraction of sampled points are accepted by "
                "CEL / CCC rejection (a sign the sampling box is far too big).",
    "KCODE.nsrck": "Neutrons per cycle. More reduces cycle-to-cycle bias and spreads the "
                   "source better; 10⁴–10⁵ is common for real problems.",
    "KCODE.rkk": "Initial guess of k-eff (only affects the first cycles).",
    "KCODE.ikz": "Inactive cycles: skipped while the fission source converges. Check "
                 "the Shannon entropy has settled before the active cycles begin.",
    "KCODE.kct": "Total cycles (inactive + active). Active cycles give the k-eff and "
                 "tally statistics.",
    "KCODE.msrk": "Storage for fission source points.",
    "KCODE.knrm": "Normalize tallies by weight (0) or by number of histories (1).",
    "KCODE.mrkp": "Maximum number of cycle values kept for the k-eff summaries.",
    "KCODE.kc8": "Summaries over all cycles (0) or active cycles only (1).",
    "KOPTS.BLOCKSIZE": "Cycles per outer iteration for kinetics / sensitivity "
                       "(iterated fission probability).",
    "KOPTS.KINETICS": "Compute point-kinetics parameters (β-eff, Λ, generation time) by "
                      "iterated fission probability.",
    "KOPTS.PRECURSOR": "Print delayed-neutron precursor group details (with KINETICS).",
    "KOPTS.KSENTAL": "Write KSEN sensitivity results to a MCTAL-like file.",
    "KOPTS.FMAT": "Compute the fission matrix (higher eigenmodes, dominance ratio).",
    "KOPTS.FMATNX": "Fission-matrix mesh: intervals in x.",
    "KOPTS.FMATNY": "Fission-matrix mesh: intervals in y.",
    "KOPTS.FMATNZ": "Fission-matrix mesh: intervals in z.",
    "SSW.SYM": "Symmetry of the surface written (spherical: only the radius matters).",
    "SSW.PTY": "Only these particle types are written.",
    "SSW.CEL": "KCODE: also write fission source points from these cells.",
    "SSR.OLD": "Surfaces of the WSSA file to read; blank: all.",
    "SSR.CEL": "Cells (fission sources) of the file to read.",
    "SSR.NEW": "Surfaces of this problem the particles start on (same as OLD when "
               "blank); several groups replicate the source.",
    "SSR.PTY": "Only these particle types are read.",
    "SSR.COL": "Read only uncollided (−1), all (0), or only collided (1) particles.",
    "SSR.WGT": "Every weight × this (rescale the source strength).",
    "SSR.TR": "Move the read source by this transformation (TRn).",
    "SSR.PSC": "Constant for the point-detector source-angle density (needed if the "
               "problem has F5 tallies).",
    "SSR.AXS": "Axis for spatial biasing of the read source.",
    "SSR.EXT": "Distribution for biasing along AXS.",
    "SSR.POA": "Particles with polar angle beyond this cosine are dropped.",
    "SSR.BCW": "Only particles that would pass a cylinder window are read (radius, z "
               "range).",
    "PHYS.emcnf": "Below this energy (MeV) neutron collisions are analog (no implicit "
                  "capture).",
    "PHYS.iunr": "Unresolved-resonance probability tables: on (more accurate for fast "
                 "and intermediate spectra) or off.",
    "FMULT.SFNU": "Mean ν of spontaneous fission (or a distribution).",
    "FMULT.WIDTH": "Width of the Gaussian ν distribution.",
    "FMULT.SFYIELD": "Spontaneous-fission neutron yield (n/s per gram).",
    "FMULT.WATT": "Watt spectrum parameters a b of the SF neutron energies.",
    "FMULT.METHOD": "How fission multiplicity is sampled (Gaussian, LLNL, FREYA). LLNL / "
                    "FREYA give correlated neutrons for coincidence counting.",
    "FMULT.DATA": "Which multiplicity data set is used.",
    "FMULT.SHIFT": "How ν is shifted to match the mean of the data.",
    "COSYP.values": "COSY map file prefix and the beam-line axes / energy map used by "
                    "magnetic transport.",
})
for _a in "xyz":
    FIELDS[f"HSRC.n{_a}"] = (f"Fission-source entropy mesh: intervals in {_a}. The Shannon "
                             "entropy over this mesh shows when the source has converged.")
    FIELDS[f"HSRC.{_a}min"] = f"Entropy mesh: lowest {_a} (cm); should cover the fuel."
    FIELDS[f"HSRC.{_a}max"] = f"Entropy mesh: highest {_a} (cm)."


def field_help(card: str, name: str):
    """Extra help for a catalog field (CARD.name, then name)."""
    return FIELDS.get(f"{card}.{name}") or FIELDS.get(name)


# Manual tab
SECTIONS["man-section"] = ("The MCNP manual's table of contents (its bookmarks). Click a title "
                           "to open the manual at that page in the main area; the arrows fold "
                           "the chapters. Type in the box to list every section whose title "
                           "has all the words.")
TIPS.update({
    "rail:Manual": "MCNP Manual — the MCNP 6.3 Theory & User Manual inside the app, with "
                   "its table of contents for browsing by chapter and section.",
    "man-filter": "Find sections by title: every word must appear (e.g. “kcode”, "
                  "“weight window”, “5.9”). Click a result to open the manual there.",
})

# Tallies › New tally › inside repeated structures (§5.9.1.5)
TIPS["rs-mode"] = ("What the tally is on: cells / surfaces of the deck picked plainly, or a "
                   "path through repeated structures — a cell inside a universe, counted "
                   "only when that universe sits in the cells (and lattice elements) you "
                   "give, level by level out to the real world.")
for _k in range(4):
    TIPS[f"rs-{_k}"] = (
        "The cells to tally: cells of a universe (U=), e.g. a pin's fuel." if _k == 0 else
        "The cells holding the level before (FILL= or a lattice's array). Leave it empty "
        "to count the level before wherever it is.")
    TIPS[f"rs-el-{_k}"] = ("Only these elements of the lattice (in brackets on the card): "
                           "i — the i-th element of the FILL array; i1:i2 j1:j2 k1:k2 — a "
                           "range; i j k, i j k — single elements.")
    TIPS[f"rs-u-{_k}"] = ("One bin for all the cells of this level (their union, in "
                          "parentheses); off: a bin for each. Bins multiply over levels.")
SECTIONS["New tally"] = SECTIONS.get("New tally", "") + (
    "\n\nInside repeated structures: a tally bin can follow a path of levels, written "
    "(c1 < c2[i j k] < c3) — c1 when it is in element [i j k] of lattice cell c2, when that "
    "is in c3 (§5.9.1.5). Each level's cells give a bin each, or one bin in parentheses.")


# Sources › Arbitrary source: variables
TIPS.update({
    "ss-add": "Another variable of your own (a radius, an angle, a shape parameter …) to "
              "build the particle's variables from.",
    "ss-reset": "Back to the start: an isotropic 1 MeV point source at the origin (w with "
                "PDF 1 on −1 … 1, φ with PDF 1 on 0 … 2π, u and v from them).",
    "ssv": "Independent: sampled — from discrete values, or from a PDF between two limits. "
           "Dependent: an equation of other variables (no loop).",
    "ssv:name": "The variable's name: a letter (with a subscript, R_1), a Greek letter "
                "(type \\nu) or a word as \\text{name}.",
    "ssv:dist": "Discrete: a table of values and probabilities (one value is a "
                "constant). PDF: an equation p between two limits, divided by its integral.",
    "ssv:pdf": "The PDF, any shape ≥ 0 (it is divided by its integral between the limits). "
               "It may use other variables (then it is sampled per particle) and the limits "
               "as v_{min}, v_{max}.",
    "ssv:lo": "The lower limit: a number, or an equation of other variables' limits "
              "(R_max …) — the same for every particle, never a variable itself.",
    "ssv:hi": "The upper limit: a number, or an equation of other variables' limits "
              "(R_max …) — the same for every particle, never a variable itself.",
    "ssv:expr": "The equation that gives this variable from others (e.g. R\\cos\\nu\\cos"
                "\\varsigma).",
    "ssv-del": "Remove this variable (equations that use it then say so).",
    "ss-add-table": "A joint table: an array over several variables, one per axis — say a "
                    "spectrum binned in energy and angle — with each axis' values, in one "
                    ".npz file (numpy.savez). Its variables are sampled together (the "
                    "Rosenblatt transformation), so they keep their correlation.",
    "ssv:file": "The table's .npz file: numpy.savez(path, values=A, axis0=…, axis1=…, …), "
                "one axisK per axis of A — n + 1 edges for a histogram axis of n entries, n "
                "points or values otherwise. A path from the deck's folder, or a full path. "
                "The entries must be ≥ 0; they need not add up to 1.",
    "ssv:hist": "What a histogram axis' entries are: each bin's content (a count or a "
                "probability, as numpy.histogramdd returns) or a density (content ÷ bin "
                "width). PDF and discrete axes don't depend on it.",
    "ssv-ax:name": "The variable this axis samples (use it in other equations, or name it "
                   "E, x … to define that one). Empty: the axis is integrated out.",
    "ssv-ax:kind": "Histogram: the entries are bins between the axis' n + 1 edges, the "
                   "variable uniform in each. PDF: a density at its n points, linear in "
                   "between. Discrete: probabilities of its n values. The file's values "
                   "must suit the kind (said on the card when they don't).",
    "ssv-addrow": "Another value with its probability.",
    "ss-rng": "Where the uniform numbers come from: one column per sampled variable, one "
              "row per particle. Pseudo-random (PCG64, Philox, SFC64, Mersenne Twister), "
              "quasi-random (Sobol', Halton: lower variance for smooth sources; Sobol' is "
              "balanced in powers of 2 particles), Latin hypercube, or your own function.",
    "ss-rng-fn": "Your generator: module:function or path/to/file.py:function, called as "
                 "function(n, d, seed) and returning an n × d array in [0, 1).",
})
COLUMNS["ssv-rows"] = {
    "value": "A value the variable takes.",
    "p": "Its probability (any non-negative numbers: divided by their sum).",
}

# Sources › Distributions › dependent (DS, §5.8.5)
TIPS.update({
    "dl-kind": "Independent: values (SI) and probabilities (SP), sampled on their own. "
               "Depends on another variable (DS): which values or distribution this "
               "variable takes follows what was sampled for another (e.g. the energy "
               "spectrum of each source cell) — SDEF writes it var=Fother=Dn.",
    "dl-ds-on": "The SDEF variable this one depends on (sampled first): its distribution's "
                "bins or values choose what this one does.",
    "dl-ds-for": "The SDEF variable this distribution is for: SDEF gets it as "
                 "var=F<depends on>=Dn when it is written.",
    "dl-ds-form": "S: a distribution per bin of the other variable · Q: a distribution per "
                  "range of its value (up to each value) · H: a value range per bin (the "
                  "value interpolated like the other one) · L: a value per bin · T: a value "
                  "for some of its values (others: MCNP's default).",
    "dl-ds-addrow": "Another row (bin, range or value).",
})
COLUMNS["dl-ds-rows"] = {"when": "The bin (S, H, L: in order), the value up to which (Q), "
                                 "or the value (T) of the variable it depends on.",
                         "then": "The distribution (S, Q: one of the deck's) or the value "
                                 "(H, L, T) this variable takes then."}

# ---------------------------------------------------------------- Data › libraries
SECTIONS["Nuclear data libraries"] = (
    "The nuclear data MCNP reads, managed as LANL's nd_manager does (same profiles, same "
    "data-path layout: either tool reads what the other made). Update fetches the "
    "repositories' lists of libraries (and the codes' xsdir rules); a library is "
    "downloaded (its archive checked against the repository's SHA-512), installed into "
    "the data path, and listed in the xsdir files written here in the order you set — "
    "one per code-support directory (e.g. xsdir_mcnp6.3, with its exclusions) and "
    "xsdir_all. The xsdir is MCNP's directory of tables (§2.3.1, DATAPATH): one line per "
    "table (ZAID.suffix, atomic weight ratio, file, temperature); a nuclide without a "
    "table is a fatal error. The one the suite reads decides which tables your "
    "materials use, the cross-section plots and the S(α,β) choices.")
TIPS.update({
    "nd-profile": "The profile in use: where its data and downloads go, which repositories "
                  "and codes' rules it uses.",
    "nd-del-profile": "Delete this profile, once you confirm (its data and downloads stay on "
                      "disk; the last profile can't be deleted).",
    "nd-new-name": "Name of a new profile (its data under ~/nuclear-data/<name>; change "
                   "the paths under Profile settings).",
    "nd-add-profile": "Add the named profile and use it.",
    "nd-data": "Where libraries are installed: MCNP's DATAPATH. The xsdir files are "
               "written here.",
    "nd-dl": "Where archives are downloaded (and the repositories' lists kept).",
    "nd-flags": "Offline: nothing is fetched (a repository on disk still works). Keep "
                "archives: an archive stays after it is installed (else it is deleted).",
    "nd-update": "Fetch every repository's list of libraries and every code's xsdir "
                 "rules. New rules wait for you to review them; new errata for installed "
                 "libraries are named.",
    "nd-all": "Tick every library the table shows (filter a column first: e.g. ✓ under "
              "Production for every production library).",
    "nd-download": "Download the ticked libraries' archives (with their errata), checked "
                   "against the repository's SHA-512.",
    "nd-jobs": "How many downloads run at once.",
    "nd-install": "Install the ticked libraries into the data path (downloading them "
                  "first when needed; errata with them).",
    "nd-uninstall": "Remove the ticked libraries' files (and their errata) from the data "
                    "path. Write the XSDIR again if they were in it.",
    "nd-cancel": "Stop: downloads stop at their next chunk (the part-done file is "
                 "removed), an install after the library it is on.",
    "nd-order-label": "The installed libraries: the ticked ones are written into the "
                      "xsdir, in this order (drag a row; Alt+↑/↓ on its tick box). When MCNP "
                      "picks a table itself it takes the first library that has one.",
    "nd-write": "Write the xsdir files from the libraries in this order (each library's "
                "errata just before it), then read the code's own one here.",
})
COLUMNS["nd-libs"] = {
    "name": "The library (↳: an erratum, installed with its library and listed before it).",
    "date": "When the repository released it.",
    "status": "Available, Downloaded (its archive is in the download path), Installed (in "
              "the data path), Erratum due (its library is installed, it isn't).",
    "prod": "✓: marked for production use by the repository.",
    "order": "Its place in the xsdir last written (blank: not in it).",
    "desc": "The repository's description."}
COLUMNS["nd-repos"] = {
    "name": "The repository's name (its folder in the download path).",
    "description": "What it is.",
    "path": "Its libraries.json: a URL, or a file (its archives' paths are then relative "
            "to it)."}
COLUMNS["nd-codes"] = {
    "name": "The code (its folder in the download path).",
    "path": "Its support file: for each xsdir to write, the tables to leave out and why."}

# ---- phantoms (Geometry › Add a body, Geometry › Phantoms, Deterministic › Phantom mode)
# and the editor's open documents
SECTIONS["Add a body"] = (
    "A macrobody (MCNP 6.3 manual §5.3.4) as a new cell of the open document: the deck, or a "
    "phantom opened from the phantom library. It is cut out of the cells it overlaps (found "
    "by sampling it), so nothing ends up in two cells. A body reaching outside the world "
    "(importance 0, or no cell) or into a cell that holds a universe is refused.")
SECTIONS["Phantoms"] = (
    "The phantom library: decks in the project folder's phantoms/ folder. A phantom (a "
    "vehicle, a shield, a person) is a deck of its own, with its cells, its materials and an "
    "F4 on its target cells whose DE / DF is the response there (a dose function). It has its "
    "own History. The Deterministic Solve's Phantom mode aims weight windows at it, wherever "
    "it might be in the open deck, without modelling it there (ordinates docs/math.md §17).")
TIPS.update({
    "geo-body-kind": "The macrobody: RPP (a box along the axes), BOX (any box), RCC "
                     "(a cylinder), SPH (a sphere), TRC (a truncated cone).",
    "geo-body-params": "Its numbers, in MCNP's order, separated by spaces (cm).",
    "geo-body-mat": "Its material: an M card of the open document, or void.",
    "geo-body-rho": "Its density: negative in g/cm³, positive in atoms/b·cm (none for void).",
    "geo-body-name": "A name for it: the $ comment on its cell and surface.",
    "geo-body-add": "Write it into the open document as a new cell, cut out of the cells "
                    "it overlaps.",
    "geo-ph-name": "The new phantom's name: its file is phantoms/<name>.i in the project "
                   "folder.",
    "geo-ph-new": "Make an empty phantom deck (a void world to add bodies to) and open it "
                  "as a document.",
    "geo-ph-open": "Open this phantom as a document (its own History; build it here).",
    "doc-tab": "Another open document: click to edit it (every tab then works on it). Its "
               "unsaved changes are kept while you work on the others.",
    "doc-close": "Close this document (asks first if it has unsaved changes).",
    "doc-read": "A file this deck READs: open it as a document.",
    "ds-ph-pick": "A phantom from the phantom library (Geometry › Phantoms).",
    "ds-ph-target": "Its target: an F4 on its cells. Its DE / DF is the response there "
                    "(none: the flux).",
    "ds-ph-add": "Aim at this phantom too (several phantoms: one FW-CADIS tally each, all "
                 "converging together).",
    "ds-ph-remove": "Stop aiming at the ticked phantoms.",
    "ds-ph-region": "The cells of this deck the phantom could be in. None picked: anywhere "
                    "in the problem (every cell but the importance-0 ones).",
    "ds-ph-cells": "Voxels across the phantom's longest side: its own mesh, fitted around "
                   "its cells with material. Finer resolves thin walls; the S_N error is "
                   "first order in the voxel size.",
    "ds-ph-sample": "Points per voxel edge for sampling the phantom's cells (s³ per voxel).",
    "ds-ph-quad": "The directions its response is read in. Finer resolves sharper "
                  "features (a porthole, a duct); its uncollided part is traced exactly "
                  "whatever the set.",
    "ds-ph-show": "Which phantom's response by direction to show.",
    "ds-ph-group": "Which energy group's response by direction to show.",
})
COLUMNS["ds-ph-table"] = {
    "name": "The phantom (its deck in the phantom library).",
    "target": "The F4 whose cells are its target.",
    "response": "The response in the target: its DE / DF, or the flux."}
