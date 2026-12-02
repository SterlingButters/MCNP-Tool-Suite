He-3 test block
1  1 -0.4   -1 2      imp:n=1
2  1 -0.4   -2        imp:n=1
3  0         1 -3     imp:n=1
4  0         3        imp:n=0

1  rpp -10 10 -10 10 -10 10
5  px 2
2  rpp  4 8 -2 2 -2 2
3  so 30

mode n
sdef pos=-6 0 0 erg=d1
si1 h 0.5 2
sp1 0 1
m1  2003 1
F4:n 2
E4  1e-6 0.1 2
F5:n 6 0 0 0
F2:n 5
F1:n 5
FMESH14:n origin=-10 -10 -10 imesh=10 iints=4 jmesh=10 jints=4 kmesh=10 kints=4
nps 1e6
