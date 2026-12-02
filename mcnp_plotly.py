#!/usr/bin/env python3
"""
mcnp_plotly -- moved into the mcnpviz package as ``mcnpviz.csg``.

This file only keeps old imports and the command line working:

    import mcnp_plotly as mp            # same names as before (mcnpviz.csg)
    python mcnp_plotly.py deck.i --3d   # same command line

The 3-D view in dash-vtk is ``python -m mcnpviz --deck deck.i`` (see mcnpviz/README.md).
Note: TR rotation matrices are now read as the manual defines them (they were transposed
here before, which rotated transformed surfaces the wrong way).
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "mcnpviz"))
import mcnpviz.csg as _csg  # noqa: E402

globals().update({k: v for k, v in vars(_csg).items() if not k.startswith("__")})
__all__ = _csg.__all__
__doc__ = (__doc__ or "") + "\n" + (_csg.__doc__ or "")

if __name__ == "__main__":
    sys.exit(_csg.main())
