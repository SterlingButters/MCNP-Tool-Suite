Converted from CAD by cadcsg
c cadcsg 2026-11-06: 1 solids, 1 void cells, world box -5.6 5.6 -5.7 5.2 -2.3 4.4 cm
c ---------------------------------------------------------- solids
1     0    1 (2 3 -4 -5:6.3 -7 8 9 10 11 12 13 6.1):-6 3  imp:n=1  $ flange
c ---------------------------------------------------------- voids
2     0    14 -15 16 -17 18 -19 #1
      imp:n=1  $ void box x -5.6..5.6 y -5.7..5.2 z -2.3..4.4
c ---------------------------------------------------------- outside
3     0    -14:15:-16:17:-18:19  imp:n=0  $ graveyard

1     1 PZ 0  $ flange
2     1 TZ 0 0 1.6 3 0.4 0.4  $ flange
3     1 CZ 1.6  $ flange
4     1 PZ 1.6  $ flange
5     1 CZ 3  $ flange
6     1 RCC 0 0 1.2 0 0 2 2.6  $ flange
7     1 CZ 5  $ flange
8     1 C/Z 0 -3.8 0.45  $ flange
9     1 C/Z -3.2908965344 -1.9 0.45  $ flange
10    1 C/Z 3.2908965344 -1.9 0.45  $ flange
11    1 C/Z -3.2908965344 1.9 0.45  $ flange
12    1 C/Z 3.2908965344 1.9 0.45  $ flange
13    1 C/Z 0 3.8 0.45  $ flange
14    PX -5.6  $ void 2, graveyard
15    PX 5.6  $ void 2, graveyard
16    PY -5.7  $ void 2, graveyard
17    PY 5.2  $ void 2, graveyard
18    PZ -2.3  $ void 2, graveyard
19    PZ 4.4  $ void 2, graveyard

mode n
tr1 0 0 0 1 0 0 0 0.939692620786 0.342020143326 0 -0.342020143326 0.939692620786
