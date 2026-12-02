ACE tables used by the tests: He-3 (ENDF/B-VII.1, `2003.710nc`) and photoatomic tables for
H (`1000.01p`, `1000.12p`) and Mg (`12000.84p`), and the thermal table of D in LiD
(`d-lid.10t`). They are the public test resources of
ACEtk (https://github.com/njoy/ACEtk, `test/resources`, BSD-3-Clause), unchanged.
Tests that need larger tables (U-235, U-238, H in H2O `h-h2o.40t`) look for them in the folder named by the
environment variable `ORDINATES_ACE_DIR` and are skipped without it.
