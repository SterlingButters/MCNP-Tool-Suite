U-235 KCODE depletion test: a core and its outer shell
1  1 -18.7  -1        imp:n=1   $ core
2  1 -18.7   1 -2     imp:n=1   $ shell
3  0         2 -3     imp:n=1
4  0         3        imp:n=0

1  rpp -4 4 -4 4 -4 4
2  rpp -7 7 -7 7 -7 7
3  rpp -9 9 -9 9 -9 9

mode n
kcode 1000 1.0 10 50
ksrc 0 0 0
m1  92235 1
