"""Sources: the deck's SDEF read and sampled as MCNP does, distributions, decay and KCODE
sources, and arbitrary sources written as surface-source files.

sdef          the general source as MCNP reads it (SDEF / SI / SP / SB / DS)
functions     MCNP's built-in source functions (-2 … -41): definitions and numbers
sampling      the suite's own sample of the source, for drawing
mcnp_sample   MCNP's own source points (the deck run with only its source sampled)
distributions SI / SP / SB distributions as recipes (pasted values, functions, equations)
equations     equations from the equation editor, evaluated with numpy
decay         what nuclides or a material emit, as source cards
ksrc          KSRC starting points in the fuel
arbitrary     particles from densities you write, written as an RSSA file
rssa          the RSSA / WSSA file format
"""
