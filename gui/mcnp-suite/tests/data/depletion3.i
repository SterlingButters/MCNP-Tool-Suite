He-3 depletion test: three cells, one thinner than a voxel
1  1 -0.4   -1        imp:n=1   $ dense block
2  1 -0.05  -2        imp:n=1   $ thin gas
3  1 -0.4   -3        imp:n=1   $ a plate thinner than a voxel
4  0         1 2 3 -4 imp:n=1
5  0         4        imp:n=0

1  rpp -8 0 -8 8 -8 8
2  rpp  2 8 -8 8 -8 8
3  rpp  0.5 0.9 -4 4 -4 4
4  rpp -10 10 -10 10 -10 10

mode n
sdef pos=-9 0 0 erg=d1
si1 h 0.5 2
sp1 0 1
m1  2003 1
nps 1e6
