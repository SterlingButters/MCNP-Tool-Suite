"""MCNP test decks (copied from the CSG evaluator's test suite, test_mcnp_plotly.py)."""
import math


DECK1 = """MESSAGE: datapath=/nonexistent

Deck one: a complete partition of space
c ------------- cells -------------
1  1 -10.0  -1                      $ fuel sphere
2  2 -2.7   1 -2
3  3 -1.0   -3 2
     4                              $ continuation line
     $ a comment-only continuation line is ignored
4  4 -0.5   -4 2
5  0        3

c ------------- surfaces -------------
1  SO 3
2  SO 6
3  RPP -10 10 -10 10 -10 10
4  RCC 0 0 -10 &
   0 0 20 1.5

c ------------- data -------------
M1 92235 1
M2 13027 1
IMP:N 1 3R 0
"""


DECK2 = """Feature deck: Booleans, quadrics, macrobodies, transformations
101 1 -1 10 -11 12 -13                    imp:n=1
102 1 -1 (-10 : 11) 12 -13                imp:n=1
103 1 -1 #101                             imp:n=1
104 1 -1 #(-14 : 15)                      imp:n=1
105 1 -1 -16 -20                          imp:n=1
106 1 -1 -19 -22                          imp:n=1
107 1 -1 -21                              imp:n=1
110 2 -1 -23                              imp:n=1
111 2 -1 -24                              imp:n=1
112 2 -1 -25                              imp:n=1
113 2 -1 -26                              imp:n=1
114 2 -1 -27                              imp:n=1
117 3 -1 -30.1 -30.2                       imp:n=1
118 3 -1 30.2                              imp:n=1
119 3 -1 30.5                              imp:n=1
120 3 -1 -40                               imp:n=1
121 3 -1 -41                               imp:n=1
122 3 -1 -42                               imp:n=1
130 like 101 but mat=7 rho=-3.3
131 like 130 but imp:n=0
140 4 -1 -31.4                             imp:n=1
141 4 -1 -99                               imp:n=1
142 4 -1 -50                               imp:n=1
143 4 -1 (-10                              imp:n=1
150 5 -1 -60                              imp:n=1
151 5 -1 -61                              imp:n=1
152 5 -1 -62                              imp:n=1
153 5 -1 -63                              imp:n=1
154 5 -1 -64                              imp:n=1
155 5 -1 65                               imp:n=1
156 5 -1 -66 -67                          imp:n=1
157 5 -1 -68 -20                          imp:n=1
160 6 -1 -69                              imp:n=1
161 6 -1 -70                              imp:n=1
162 6 -1 -71                              imp:n=1
163 6 -1 -72                              imp:n=1
164 6 -1 -73                              imp:n=1
166 6 -1 -74                              imp:n=1
167 6 -1 -75                              imp:n=1
168 6 -1 -76                              imp:n=1
169 6 -1 -77                              imp:n=1
170 6 -1 -78                              imp:n=1
171 6 -1 -79                              imp:n=1
172 6 -1 +80                              imp:n=1
180 7 -1 -81.1                            imp:n=1
181 7 -1 -81.2                            imp:n=1
182 7 -1 -81.3                            imp:n=1
183 7 -1  81.2                            imp:n=1
184 8 -1 -82.1                            imp:n=1
185 8 -1 -82.2                            imp:n=1
186 8 -1  82.4                            imp:n=1
187 8 -1 -82.5                            imp:n=1
188 8 -1 -82                              imp:n=1

10 PX 1
11 PX 4
12 PY -2
13 PY 2
14 CZ 1
15 S 5 5 5 2
16 KZ 0 1
19 SQ 0.25 0.1111111111111111 1 0 0 0 -1 0 0 0
20 GQ 1 1 1 0 0 0 0 0 0 -4
21 TZ 0 0 0 4 1 0.5
22 P 1 1 0 3
23 BOX 0 0 0 2 0 0 0 3 0 0 0 4
24 TRC 0 0 0 0 0 5 2 1
25 RHP 0 0 0 0 0 4 2 0 0
26 REC 0 0 0 0 0 5 3 0 0 0 1.5 0
27 SPH 10 0 0 1
30 RPP -1 1 -2 2 -3 3
31 TRC 0 0 0 0 0 1 1 0.5
40 1 PX 2
41 2 SO 1
42 3 SO 1
50 ELL 0 0 0 1 1 1 0.5
60 SQ 1 1 1 0 0 0 -4 1 2 3
61 SQ 1 1 1 -1 0 0 0 0 0 0
62 GQ 1 1 0 -2 0 0 0 0 0 -1
63 GQ 0 1 1 0 2 0 0 0 0 -4
64 GQ 1 0 1 0 0 2 0 0 0 -4
65 GQ 0 0 0 0 0 0 1 2 3 -6
66 K/X 1 2 3 0.5
67 S 1 2 3 5
68 KX 0 1 +1
69 C/Y 2 3 1.5
70 CX 2
71 CY 1
72 SX 3 2
73 SZ -3 2
74 TX 0 0 0 4 1 0.5
75 TY 1 2 3 3 0.8 0.4
76 RCC 1 1 1 2 2 2 1
77 BOX 0 0 0 1 1 0 -1 1 0 0 0 2
78 REC 0 0 0 0 0 5 3 0 0 1.5
79 RHP 0 0 0 0 0 4 2 0 0 1 1.7320508075688772 0 -1 1.7320508075688772 0
80 PZ 1
81 RCC 0 0 -1 0 0 3 1.5
82 BOX 1 1 0  2 2 0  -1 1 0  0 0 3

*TR1 0 0 0 90 180 90 0 90 90 90 90 0
TR2 5 0 0
TR3 5 0 0 1 0 0 0 1 0 0 0 1 -1
M1 1001 2 8016 1
"""


DECK_LAT = """Square pin lattice
1  1 -10   -1           u=1 imp:n=1        $ fuel, r = 0.5
2  2 -1     1           u=1 imp:n=1        $ water
3  3 -6    -2           u=3 imp:n=1        $ thick rod, r = 0.8
4  2 -1     2           u=3 imp:n=1
10 4 -2.7  -11 12 -13 14 lat=1 u=2 imp:n=1
           fill=-1:1 -1:1 0:0  1 3 1
                               1 2 1 (5)
                               3 2R
100 0  -20 fill=2 imp:n=1
101 0   20        imp:n=0

1  cz 0.5
2  cz 0.8
11 px 1
12 px -1
13 py 1
14 py -1
20 rpp -3 3 -3 3 -2 2

tr5 0.4 0 0
m1 92235 1
m2 1001 2 8016 1
m3 26000 1
m4 13027 1
"""


def hex_deck(order=(1, 2, 3, 4, 5, 6), rmax=2.75):
    """LAT=2, pitch 2 (flat-to-flat), side planes listed in ``order`` (MCNP order is 1..6)."""
    c, s = 0.5, math.sqrt(3) / 2
    planes = {1: "px 1", 2: "px -1", 3: f"p {c} {s} 0 1", 4: f"p {c} {s} 0 -1",
              5: f"p {-c} {s} 0 1", 6: f"p {-c} {s} 0 -1"}
    geom = " ".join(("-" if k % 2 else "") + str(10 + k) for k in order)
    fill = " ".join(str(hex_univ(i, j)) for j in range(-2, 3) for i in range(-2, 3))
    return (f"hex lattice\n"
            f"1 1 -10 -1 u=1 imp:n=1\n2 2 -1 1 u=1 imp:n=1\n"
            f"3 3 -6 -2 u=3 imp:n=1\n4 2 -1 2 u=3 imp:n=1\n"
            f"10 4 -2.7 {geom} lat=2 u=2 imp:n=1 fill=-2:2 -2:2 0:0 {fill}\n"
            f"100 0 -20 fill=2 imp:n=1\n101 0 20 imp:n=0\n\n"
            f"1 cz 0.5\n2 cz 0.6\n"
            + "".join(f"{10 + k} {planes[k]}\n" for k in range(1, 7))
            + f"20 rcc 0 0 -1 0 0 2 {rmax}\n\nm1 92235 1\nm2 1001 2 8016 1\nm3 26000 1\nm4 13027 1\n")


def hex_univ(i, j):
    return 2 if (i, j) == (0, 0) else (1 if (i + j) % 2 == 0 else 3)


DECK_NEST = """Nested universes, TRCL and FILL transformations
1  1 -10  -1                 u=1 imp:n=1          $ pin r = 0.3
2  2 -1    1                 u=1 imp:n=1
10 4 -2.7 -11 12 -13 14 lat=1 u=2 imp:n=1 fill=0:1 0:1 0:0  1 1 1 2
100 0  -20 fill=2                        imp:n=1
101 like 100 but trcl=(10 0 0)
102 like 100 but *trcl=(0 20 0  90 0 90  180 90 90  90 90 0)
103 0  -21 *fill=2 (30 0 0  90 0 90  180 90 90  90 90 0)  imp:n=1
110 3 -7  -50                            imp:n=1
111 like 110 but trcl=(0 2 0)
120 0  #100 #101 #102 #103 #110 #111     imp:n=0

1  cz 0.3
11 px 0.5
12 px -0.5
13 py 0.5
14 py -0.5
20 rpp -0.5 1.5 -0.5 1.5 -1 1
21 rpp 28.5 30.5 -0.5 1.5 -1 1
50 s 40 0 0 0.5

m1 92235 1
m2 1001 2 8016 1
m3 26000 1
m4 13027 1
"""
