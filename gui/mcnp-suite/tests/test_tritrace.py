"""Ray tracing of triangle parts (the plotter's Ray trace view of CAD files)."""
import numpy as np
import pytest

from mcnp_suite import siblings

siblings.ensure_path()
raytrace = pytest.importorskip("mcnpviz.raytrace")
from mcnp_suite.geometry import tritrace  # noqa: E402


def box(lo, hi):
    x0, y0, z0 = lo
    x1, y1, z1 = hi
    V = np.array([[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
                  [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]], float)
    F = np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4],
                  [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]])
    return V, F                                   # outward normals


def parts(*boxes, flip=()):
    Vs, Fs, own, base = [], [], [], 0
    for i, (lo, hi) in enumerate(boxes):
        V, F = box(lo, hi)
        if i in flip:
            F = F[:, ::-1]
        Vs.append(V)
        Fs.append(F + base)
        own.append(np.full(len(F), i))
        base += len(V)
    return np.concatenate(Vs), np.concatenate(Fs), np.concatenate(own)


CAM = raytrace.Camera((0, 0, 10), (0, 0, 0), (0, 1, 0), parallel=True, parallel_scale=2.0)


def centre(frame):
    i, j = frame.height // 2, frame.width // 2
    return frame.t[i, j], frame.index[i, j], frame.code[i, j], frame.normal[i, j]


@pytest.mark.parametrize("flip", [(), (0,)])
def test_faces_and_cut_faces(flip):
    tr = tritrace.TriangleTracer(*parts(((-1, -1, -1), (1, 1, 1)), flip=flip))
    f = tr.render(CAM, 40, 40)
    t, idx, code, n = centre(f)
    assert abs(t - 9) < 1e-9 and idx == 0 and code == 0 and n[2] > 0.99
    assert f.hit.sum() == 20 * 20                # the box is half the picture each way
    # cut away z > 0.25: the cut face, at the plane, facing the camera
    f = tr.render(CAM, 40, 40, planes=[((0, 0, 1), 0.25)])
    t, idx, code, n = centre(f)
    assert abs(t - 9.75) < 1e-9 and idx == 0 and code == tritrace.CODE_PLANE and n[2] > 0.99
    # a plane that misses the part leaves its face alone
    f = tr.render(CAM, 40, 40, planes=[((0, 0, 1), 5.0)])
    assert abs(centre(f)[0] - 9) < 1e-9 and centre(f)[2] == 0


def test_two_parts_hidden_and_box():
    tr = tritrace.TriangleTracer(*parts(((-1, -1, -1), (1, 1, 1)), ((-1, -1, -4), (1, 1, -2))))
    f = tr.render(CAM, 20, 20)
    assert centre(f)[1] == 0
    f = tr.render(CAM, 20, 20, hidden=[0])
    t, idx, _, _ = centre(f)
    assert idx == 1 and abs(t - 12) < 1e-9
    # the scene box: entering through its top face inside part 0 shows a cut face there
    f = tr.render(CAM, 20, 20, box=((-3, -3, -5), (3, 3, 0.5)))
    t, idx, code, _ = centre(f)
    assert idx == 0 and abs(t - 9.5) < 1e-9 and code == tritrace.CODE_PLANE - 5


def test_picture(tmp_path):
    V, F, own = parts(((-1, -1, -1), (1, 1, 1)))
    pic = tritrace.TrianglePicture(tritrace.TriangleTracer(V, F, own), (-2, -2, -2), (2, 2, 2),
                                   [(200, 30, 30)])
    cam = {"position": [5, 4, 3], "focalPoint": [0, 0, 0], "viewUp": [0, 0, 1],
           "viewAngle": 30, "w": 120, "h": 90, "key": "k"}
    out = pic.shot(cam, "view", planes=[((1, 0, 0), 0.0)])
    assert out["color"].startswith("data:image/png;base64,") and out["hits"] > 0
    assert out["note"].startswith("ray traced")
