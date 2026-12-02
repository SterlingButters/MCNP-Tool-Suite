"""Runs: running MCNP, a run's files and results, and solves made from them.

runner          running the deck here or on a server (SSH)
runfiles        finding a run's files, and the geometry to draw its results with
project         the project browser's model: a folder's decks and their runs
mctal           the MCTAL reader
wwgen           mesh weight windows from FMESH results (MAGIC)
deterministic   the deck as a deterministic (S_N) problem, solved with ``ordinates``
reactor         KCODE runs at a power; the core's group constants and buckling
"""
