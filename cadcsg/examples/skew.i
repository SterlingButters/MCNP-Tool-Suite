Converted from CAD by cadcsg
c cadcsg 2026-11-06: 5 solids, 1 void cells, world box 0 16.8 -0.8 10.6 -0.8 4.3 cm
c ---------------------------------------------------------- solids
1     0    -1  imp:n=1  $ tilted frustum
2     0    2 3 -4 -5 6 -7 8  imp:n=1  $ block with tilted hole
3     0    9 3 -10 -5 6 -11 12  imp:n=1  $ tilted countersink
4     0    -13  imp:n=1  $ skew rod
5     0    14 -15 16 -17 6 -18  imp:n=1  $ turned box
c ---------------------------------------------------------- voids
6     0    19 -20 21 -22 23 -24 #1 #2 #3 #4 #5
      imp:n=1  $ void box x 0..16.8 y -0.8..10.6 z -0.8..4.3
c ---------------------------------------------------------- outside
7     0    -19:20:-21:22:-23:24  imp:n=0  $ graveyard

1     1 TRC 0 0 0 0 0 2.5 1.2 0.6  $ tilted frustum
2     PX 6  $ block with tilted hole
3     PY 0  $ block with tilted hole, tilted countersink
4     PZ 2  $ block with tilted hole
5     PY 4  $ block with tilted hole, tilted countersink
6     PZ 0  $ block with tilted hole, tilted countersink, turned box
7     PX 10  $ block with tilted hole
8     2 CZ 0.5  $ block with tilted hole
9     PX 12  $ tilted countersink
10    PZ 1.5  $ tilted countersink
11    PX 16  $ tilted countersink
12    3 TRC 0 0 0 0 0 1.2 0.0001 1.2  $ tilted countersink
13    4 RCC 0 0 0 0 0 3 0.4  $ skew rod
14    5 PX 0  $ turned box
15    5 PX 2  $ turned box
16    5 PY 0  $ turned box
17    5 PY 1  $ turned box
18    5 PZ 1  $ turned box
19    PX 0  $ void 6, graveyard
20    PX 16.8  $ void 6, graveyard
21    PY -0.8  $ void 6, graveyard
22    PY 10.6  $ void 6, graveyard
23    PZ -0.8  $ void 6, graveyard
24    PZ 4.3  $ void 6, graveyard

mode n
tr1 2 2 1 1 0 0 0 0.866025403784 0.5 0 -0.5 0.866025403784
tr2 8 2 1 0.95430440763 0.093579257168 -0.283806307552 0 0.949705125315
      0.313145613015 0.29883623873 -0.29883623873 0.906307787037
tr3 13.692181871 2 0.654276641293 0.939692620786 0 -0.342020143326 0 1 0
      0.342020143326 0 0.939692620786
tr4 3 8 0.5 0.89348211018 0.14733771728 -0.424242048664 0 0.944651962395
      0.328074183598 0.449098785111 -0.293128413857 0.844029628746
tr5 9.1898810964 8.2294759173 0 0.956304755963 0.292371704723 0 -0.292371704723
      0.956304755963 0 0 0 1
