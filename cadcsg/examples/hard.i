Converted from CAD by cadcsg
c cadcsg 2026-11-06: 9 solids, 2 void cells, world box -0.9 17.9 -0.9 16.9 -1.4 4.9 cm
c ---------------------------------------------------------- solids
1     0    -1 2 (-3:-4 5 -6 7 -8)  imp:n=1  $ convex fillet
2     0    -1 -9 10 11 2 -12 5 #(13 14 15)  imp:n=1  $ concave fillet
3     0    16 5 -17 -9 2 -18 19 20  imp:n=1  $ countersunk plate
4     0    -21 22  imp:n=1  $ tilted bar
5     0    -23  imp:n=1  $ o-ring
6     0    -24 25 -26 2  imp:n=1  $ grooved shaft
7     0    -27 2  imp:n=1  $ dome
8     0    -28 29  imp:n=1  $ bead
9     0    -30 2 -1 #(31 32 33)  imp:n=1  $ rounded puck
c ---------------------------------------------------------- voids
10    0    34 -12 35 -36 37 -38 #1 #2 #4 #5 #7 #8
      imp:n=1  $ void box x -0.9..10 y -0.9..16.9 z -1.4..4.9
11    0    12 -39 35 -36 37 -38 #3 #5 #6 #9
      imp:n=1  $ void box x 10..17.9 y -0.9..16.9 z -1.4..4.9
c ---------------------------------------------------------- outside
12    0    -34:39:-35:36:-37:38  imp:n=0  $ graveyard

1     PZ 2  $ convex fillet, concave fillet, rounded puck
2     PZ 0  $ convex fillet, concave fillet, countersunk plate +3
3     C/Z 3 2 1  $ convex fillet
4     PX 4  $ convex fillet
5     PY 0  $ convex fillet, concave fillet, countersunk plate
6     PY 3  $ convex fillet
7     PX 0  $ convex fillet
8     P 0.7071067812 0.7071067812 0 4.242640687  $ convex fillet
9     PY 4  $ concave fillet, countersunk plate
10    PX 6  $ concave fillet
11    C/Z 7.5 1.5 0.5  $ concave fillet
12    PX 10  $ concave fillet, void 10, void 11
13    PX 7  $ concave fillet
14    PY 1  $ concave fillet
15    P 0.7071067812 0.7071067812 0 6.01040764  $ concave fillet
16    PX 12  $ countersunk plate
17    PZ 1.5  $ countersunk plate
18    PX 16  $ countersunk plate
19    K/Z 14 2 0.5 1 1  $ countersunk plate
20    C/Z 14 2 0.4  $ countersunk plate
21    1 RPP 0 5 0 1 0 1  $ tilted bar
22    1 C/Z 2.5 0.5 0.25  $ tilted bar
23    TZ 10 8 1 1.5 0.3 0.3  $ o-ring
24    C/Z 16 8 1  $ grooved shaft
25    TZ 16 8 2 1 0.3 0.3  $ grooved shaft
26    PZ 4  $ grooved shaft
27    S 2 14 0 2  $ dome
28    S 8 14 1 1.2  $ bead
29    C/Z 8 14 0.4  $ bead
30    C/Z 13 14 1.5  $ rounded puck
31    TZ 13 14 1.6 1.1 0.4 0.4  $ rounded puck
32    PZ 1.6  $ rounded puck
33    C/Z 13 14 1.1  $ rounded puck
34    PX -0.9  $ void 10, graveyard
35    PY -0.9  $ void 10, void 11, graveyard
36    PY 16.9  $ void 10, void 11, graveyard
37    PZ -1.4  $ void 10, void 11, graveyard
38    PZ 4.9  $ void 10, void 11, graveyard
39    PX 17.9  $ void 11, graveyard

mode n
tr1 0.403323580137 6.5372051126 1.462794887394 0.838670567945 0.385117954958
      -0.385117954958 -0.385117954958 0.919335283973 0.080664716027
      0.385117954958 0.080664716027 0.919335283973
