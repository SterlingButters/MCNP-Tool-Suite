// Hand-written MCNP reference data that is NOT in the TextMate grammar or the
// snippet file. Particles, the by-points surfaces and the TMP/WWN note were
// checked against the MCNP6.3 manual (Table 4.3, 5.2, 5.3.2, 5.3.3); the rest
// comes from general MCNP knowledge, so edit freely: this file is never
// overwritten by `npm run gen`.

/** Particle designators offered after `:` (imp:n, phys:p, f4:n,p ...). */
export const PARTICLES = [
  {label: "n", detail: "neutron"},
  {label: "p", detail: "photon"},
  {label: "e", detail: "electron"},
  {label: "h", detail: "proton"},
  {label: "d", detail: "deuteron"},
  {label: "t", detail: "triton"},
  {label: "s", detail: "helion (3He)"},
  {label: "a", detail: "alpha particle"},
  {label: "f", detail: "positron"},
  {label: "q", detail: "anti-neutron"},
  {label: "g", detail: "anti-proton"},
  {label: "u", detail: "electron neutrino"},
  {label: "v", detail: "muon neutrino"},
  {label: "l", detail: "lambda baryon"},
  {label: "b", detail: "anti lambda baryon"},
  {label: "x", detail: "cascade (xi) baryon"},
  {label: "c", detail: "anti cascade baryon"},
  {label: "y", detail: "negative cascade baryon"},
  {label: "w", detail: "positive cascade baryon"},
  {label: "o", detail: "omega baryon"},
  {label: "z", detail: "neutral pion"},
  {label: "k", detail: "positive kaon"},
]

/**
 * Particle symbols that are not letters (manual Table 4.3). They can follow a
 * ':' like the letters do (f6:n,+); '#' stands for all heavy ions.
 */
export const PARTICLE_PUNCT = {
  "|": "negative muon", "!": "positive muon", "<": "anti electron neutrino", ">": "anti muon neutrino",
  "/": "positive pion", "*": "negative pion", "%": "short kaon", "^": "long kaon", "?": "negative kaon",
  "+": "positive sigma baryon", "-": "negative sigma baryon", "_": "anti positive sigma baryon",
  "~": "anti negative sigma baryon", "@": "anti omega baryon", "#": "heavy ions",
}

/** Keywords that follow the geometry on a cell card. */
export const CELL_KEY_DOCS = {
  imp: "Cell importance, per particle: imp:n=1. 0 kills the particle.",
  vol: "Cell volume (cm³), used by tally normalisation.",
  pwt: "Photon weight factor for photon production in the cell.",
  ext: "Exponential transform (stretching) parameter, per particle.",
  fcl: "Forced collision control, per particle.",
  wwn: "Lower weight-window bound (WWNi:p).",
  dxc: "DXTRAN contribution probability for the cell.",
  nonu: "Turn off fission in this cell (1 = fission off, 2 = analog).",
  pd: "Probability of contribution to point/ring detector tallies.",
  tmp: "Cell temperature in MeV, per time step.",
  trcl: "Transformation applied to the cell: a TRn number or an inline (o1 o2 o3 ...) list.",
  lat: "Lattice type (1 = hexahedral, 2 = hexagonal prism).",
  fill: "Fill the cell with a universe or lattice.",
  elpt: "Cell-by-cell lower energy cutoff, per particle.",
  cosy: "Selects a COSY magnetic transfer map for the cell.",
  bflcl: "Selects a magnetic field definition for the cell.",
  unc: "Controls uncollided secondary particles.",
  u: "Universe number this cell belongs to.",
}

/** Surface mnemonics on a surface card. */
export const SURFACE_DOCS = {
  p: "General plane: Ax + By + Cz - D = 0",
  px: "Plane normal to the X axis",
  py: "Plane normal to the Y axis",
  pz: "Plane normal to the Z axis",
  so: "Sphere centred at the origin",
  s: "General sphere (x y z R)",
  sx: "Sphere centred on the X axis",
  sy: "Sphere centred on the Y axis",
  sz: "Sphere centred on the Z axis",
  cx: "Cylinder on the X axis",
  cy: "Cylinder on the Y axis",
  cz: "Cylinder on the Z axis",
  "c/x": "Cylinder parallel to the X axis",
  "c/y": "Cylinder parallel to the Y axis",
  "c/z": "Cylinder parallel to the Z axis",
  kx: "Cone on the X axis",
  ky: "Cone on the Y axis",
  kz: "Cone on the Z axis",
  "k/x": "Cone parallel to the X axis",
  "k/y": "Cone parallel to the Y axis",
  "k/z": "Cone parallel to the Z axis",
  sq: "Ellipsoid, hyperboloid or paraboloid with axes parallel to the coordinate axes",
  gq: "General quadric with axes not parallel to the coordinate axes",
  tx: "Elliptical or circular torus, axis parallel to X",
  ty: "Elliptical or circular torus, axis parallel to Y",
  tz: "Elliptical or circular torus, axis parallel to Z",
  x: "Surface symmetric about the X axis, defined by one to three (x, r) points",
  y: "Surface symmetric about the Y axis, defined by one to three (y, r) points",
  z: "Surface symmetric about the Z axis, defined by one to three (z, r) points",
}

/** Surface mnemonics the manual lists (5.3.2) that the TextMate grammar does not know. */
export const EXTRA_SURFACE_TYPES = {x: "quadric", y: "quadric", z: "quadric"}

export const CATEGORY_LABEL = {
  geometry: "geometry",
  material: "material",
  physics: "physics",
  source: "source",
  tally: "tally",
  perturbation: "perturbation",
  mesh: "mesh tally",
  variance: "variance reduction",
  control: "control",
  misc: "miscellaneous",
  macrobody: "macrobody",
}

/** Parameter names for quadric surfaces (macrobody parameters come from the snippets). */
export const SURFACE_PARAMS = {
  p: ["A", "B", "C", "D"],
  px: ["D (x position)"], py: ["D (y position)"], pz: ["D (z position)"],
  so: ["R (radius)"],
  s: ["x", "y", "z", "R (radius)"],
  sx: ["x (centre)", "R (radius)"], sy: ["y (centre)", "R (radius)"], sz: ["z (centre)", "R (radius)"],
  cx: ["R (radius)"], cy: ["R (radius)"], cz: ["R (radius)"],
  "c/x": ["y", "z", "R (radius)"], "c/y": ["x", "z", "R (radius)"], "c/z": ["x", "y", "R (radius)"],
  kx: ["x (apex)", "t² (tan² of half angle)", "±1 (which sheet, optional)"],
  ky: ["y (apex)", "t² (tan² of half angle)", "±1 (which sheet, optional)"],
  kz: ["z (apex)", "t² (tan² of half angle)", "±1 (which sheet, optional)"],
  "k/x": ["x (apex)", "y (apex)", "z (apex)", "t²", "±1 (optional)"],
  "k/y": ["x (apex)", "y (apex)", "z (apex)", "t²", "±1 (optional)"],
  "k/z": ["x (apex)", "y (apex)", "z (apex)", "t²", "±1 (optional)"],
  sq: ["A", "B", "C", "D", "E", "F", "G", "x (centre)", "y (centre)", "z (centre)"],
  gq: ["A", "B", "C", "D", "E", "F", "G", "H", "J", "K"],
  tx: ["x", "y", "z", "A (axial radius)", "B (radius of ellipse, axial direction)", "C (radius of ellipse, radial direction)"],
  ty: ["x", "y", "z", "A (axial radius)", "B (radius of ellipse, axial direction)", "C (radius of ellipse, radial direction)"],
  tz: ["x", "y", "z", "A (axial radius)", "B (radius of ellipse, axial direction)", "C (radius of ellipse, radial direction)"],
  x: ["x1", "r1", "x2 (optional)", "r2", "x3 (optional)", "r3"],
  y: ["y1", "r1", "y2 (optional)", "r2", "y3 (optional)", "r3"],
  z: ["z1", "r1", "z2 (optional)", "r2", "z3 (optional)", "r3"],
}

/** Element symbols by atomic number (index = Z). */
export const ELEMENTS = ("n H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr " +
  "Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg " +
  "Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm").split(" ")

/** Library-id class letter (the `c` in 92235.80c). */
export const LIBRARY_CLASSES = {
  c: "continuous-energy neutron",
  d: "discrete-reaction neutron",
  t: "thermal S(α,β) neutron",
  y: "dosimetry",
  p: "continuous-energy photoatomic",
  u: "photonuclear",
  e: "continuous-energy electron",
  m: "multigroup neutron",
  g: "multigroup photon",
  h: "proton",
}

/** Data-entry shorthand available on most data cards. */
export const SHORTHAND = {
  r: "Repeat: repeats the preceding entry n times (4R = four more copies).",
  i: "Interpolate: inserts n linear interpolates between the entries before and after (2I).",
  ilog: "Log interpolate: inserts n logarithmic interpolates between the entries before and after.",
  m: "Multiply: a new entry equal to the preceding entry times the number in front (2M).",
  j: "Jump: skips n entries and leaves them at their defaults (3J).",
}
