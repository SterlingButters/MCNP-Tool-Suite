zoned core: 5x5 assemblies of 3x3 He-3 pins, an absorber slab on the +x side
1  1 -0.05  -1        u=1 imp:n=1   $ fuel gas
2  0         1        u=1 imp:n=1   $ gap
3  1 -0.05  -1        u=3 imp:n=1   $ fuel gas, design B
4  2 -0.4    1        u=3 imp:n=1   $ absorber sleeve, design B
10 0 -11 12 -13 14 lat=1 u=2 imp:n=1 fill=-1:1 -1:1 0:0 1 8R
11 0 -11 12 -13 14 lat=1 u=5 imp:n=1 fill=-1:1 -1:1 0:0 1 1 1 1 3 1 1 1 1
40 0 -41 42 -43 44 lat=1 u=10 imp:n=1 fill=-2:2 -2:2 0:0
         6 2 2 2 6
         2 2 2 2 2
         2 2 5 2 2
         2 2 2 2 2
         6 2 2 2 6
50 0 -61 u=6 imp:n=1   $ an empty corner
20 0 -21 fill=10 imp:n=1   $ the core
30 2 -0.4 -31 imp:n=1   $ absorber slab
31 0 21 31 -32 imp:n=1
99 0 32 imp:n=0

1  cz 0.4
11 px 0.6
12 px -0.6
13 py 0.6
14 py -0.6
21 rpp -9 9 -9 9 -5 5
31 rpp 9 13 -9 9 -5 5
32 rpp -20 20 -20 20 -6 6
41 px 1.8
42 px -1.8
43 py 1.8
44 py -1.8
61 so 100

mode n
sdef pos=0 0 0 erg=d1
si1 h 0.5 2
sp1 0 1
m1  2003 1
m2  2003 1
nps 1e6
