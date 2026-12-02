#!/usr/bin/env python3
"""A stand-in for MCNP in the tests: reads i=<deck>, checks the source-only cards, and
writes an HDF5 PTRAC (n=<name> -> <name>p.h5) whose source events come from the suite's
own sampler, so a test can compare them with what it expects. FAKE_MCNP_FAIL=1 in the
environment, or in the deck, writes an output file with a fatal error and no PTRAC."""
import os
import sys

here = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(here, "..", "..")]

args = dict(a.split("=", 1) for a in sys.argv[1:] if "=" in a)
deck = open(args["i"]).read()
name = args.get("n", "ptrac.")
if os.environ.get("FAKE_MCNP_FAIL") or "FAKE_MCNP_FAIL" in deck:
    open(name + "o", "w").write(" fatal error.  bad trouble in subroutine sourcb\n")
    sys.exit(1)
from mcnp_suite.deck import cardio  # noqa: E402  (first: it puts mcnpviz on sys.path)
from mcnp_suite.source import sampling  # noqa: E402
from mcnpviz.testing import write_ptrac  # noqa: E402, I001

nps = int(float(cardio.get(deck, "NPS")[0]))
assert cardio.get(deck, "PTRAC") == ["FILE=HDF5", "EVENT=SRC"], cardio.get(deck, "PTRAC")
s = sampling.sample(deck, nps, seed=99)
codes = {"n": 1, "p": 2, "e": 3, "h": 9}
hist = {}
for i in range(s.n):
    hist[i + 1] = [{"kind": "source", "x": s.xyz[i, 0], "y": s.xyz[i, 1], "z": s.xyz[i, 2],
                    "energy": s.erg[i], "time": s.tme[i], "dir": tuple(s.uvw[i]),
                    "cell": 1, "particle": codes.get(str(s.par[i]).lower(), 1)}]
write_ptrac(name + "p.h5", hist)
open(name + "o", "w").write(f" run terminated when {nps} particle histories were done.\n"
                            f" datapath={os.environ.get('DATAPATH', '')}\n")
