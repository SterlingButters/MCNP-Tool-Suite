Deck with an embedded mesh
1   0  -1 fill=1 imp:n=1   $ holds the mesh
2   0   1 imp:n=0          $ graveyard
11  1 -7.9 0 u=1 imp:n=1   $ steel
12  2 -2.7 0 u=1 imp:n=1   $ aluminium
13  0 0 u=1 imp:n=1        $ background

1  rpp -1 3 -1 2 -1 2

mode n
m1 26056 1
m2 13027 1
embed1 meshgeo=abaqus mgeoin=um_part.inp meeout=um_part.eeout length=1.0
     background=13 matcell=1 11 2 12
nps 10
