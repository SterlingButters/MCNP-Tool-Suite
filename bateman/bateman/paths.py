"""Default data locations.

The data folders sit next to the ``bateman`` package::

    <root>/decay/       ENDF/B-VIII.0 decay sublibrary (dec-ZZZ_Xx_AAA.endf)
    <root>/photon_xs/   photon cross sections and responses (1.xs ... 92.xs, Tissue.xs)

Set the environment variable ``BATEMAN_DATA`` to use a different root.
"""
import os
from pathlib import Path

ROOT = Path(os.environ.get('BATEMAN_DATA') or Path(__file__).resolve().parents[1])
DECAY_DIR = ROOT / 'decay'
PHOTON_XS_DIR = ROOT / 'photon_xs'
