"""Synthetic 4-group data (fast -> thermal), isotropic scattering, downscatter only.
Materials: 0 void, 1 concrete-like (the room), 2 steel-like (the shield template),
3 "black" (concrete's total cross section, no scattering: a source block that reflects
nothing back), 4 a strongly moderating concrete (a room full of slow neutrons)."""
import numpy as np

G = 4
st = np.array([[0.0, 0.0, 0.0, 0.0],
               [0.15, 0.35, 0.50, 0.60],
               [0.30, 0.80, 1.00, 1.20],
               [0.15, 0.35, 0.50, 0.60],
               [0.15, 0.35, 0.50, 0.60]])
ss = np.zeros((5, G, G))
ss[1] = [[0.08, 0.05, 0.01, 0.00],
         [0.00, 0.20, 0.12, 0.00],
         [0.00, 0.00, 0.30, 0.15],
         [0.00, 0.00, 0.00, 0.45]]
ss[2] = [[0.18, 0.08, 0.01, 0.00],
         [0.00, 0.55, 0.15, 0.02],
         [0.00, 0.00, 0.70, 0.15],
         [0.00, 0.00, 0.00, 0.80]]
ss[4] = [[0.06, 0.08, 0.005, 0.00],
         [0.00, 0.15, 0.19, 0.00],
         [0.00, 0.00, 0.25, 0.24],
         [0.00, 0.00, 0.00, 0.58]]
VOID, CONCRETE, STEEL, BLACK, WET = 0, 1, 2, 3, 4   # BLACK: concrete's sigma_t, no scattering;
                                                    # WET: a strongly moderating concrete
response = np.array([1.0, 0.3, 0.1, 0.05])     # dose-like weights of the flux behind
spectrum = np.array([0.7, 0.2, 0.1, 0.0])       # the point source's group probabilities


def mgxs():
    import ordinates as od
    return od.MGXS(st, ss[:, None], names=["void", "concrete", "steel", "black", "wet"])
