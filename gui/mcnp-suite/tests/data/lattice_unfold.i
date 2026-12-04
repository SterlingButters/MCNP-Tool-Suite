two 3x3 lattices of pins (one placed twice)
1 1 -10.0 -1 u=1 imp:n=1           $ fuel
2 2 -1.0   1 u=1 imp:n=1           $ water
10 0 -11 12 -13 14 lat=1 u=2 imp:n=1 fill=-1:1 -1:1 0:0 1 8R
20 0 -21 fill=2 imp:n=1            $ window left
21 0 -22 fill=2 (10 0 0) imp:n=1   $ window right
30 2 -1.0 21 22 -30 imp:n=1
99 0 30 imp:n=0

1 cz 0.4
11 px 0.6
12 px -0.6
13 py 0.6
14 py -0.6
21 rpp -1.8 1.8 -1.8 1.8 -1 1
22 rpp 8.2 11.8 -1.8 1.8 -1 1
30 rpp -5 15 -5 5 -5 5

m1 92235 1
m2 1001 2 8016 1
f4:n 1
