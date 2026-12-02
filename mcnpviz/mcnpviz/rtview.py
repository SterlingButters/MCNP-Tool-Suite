"""
Ray-traced pictures inside a dash-vtk View (``mcnpviz.raytrace`` makes them).

vtk.js stays the one renderer and owns the camera, the interaction and every other layer.
The server traces the camera the View is showing and sends back, per pixel, a colour and a
depth.  Right after each of vtk.js's own renders the browser draws that picture into the
same WebGL canvas as one screen-filling triangle whose fragment shader writes the traced
depth, so the traced geometry is depth-tested, pixel by pixel, against everything vtk.js
drew: the walls and grid behind it, FMESH faces, particle tracks.

While the camera moves there is no picture for it yet: the mesh layers named as
*stand-ins* show instead (a coarse marching-cubes mesh is enough), and are hidden again
the moment the picture for the new camera arrives.

Wiring (ids under ``id``; ``view_id`` is the dash_vtk.View's id)::

    layout     *rtview.stores(id), and rtview.badge(view_id) inside the view's box
    register   rtview.register(app, id, refresh=[Input(planes), Input(hidden), ...])
               @app.callback(Output(f"{id}-rt-pic", "data"), Input(f"{id}-rt-cam", "data"),
                             State(planes), State(hidden), ...)
               def trace(cam, planes, hidden, ...):            # the host's own callback
                   return RayPicture(...).shot(cam, view_id, planes, hidden,
                                               cancel=rtview.latest(id, cam))
    switch     write rtview.config(id, view_id, on, standins, key) to f"{id}-rt-cfg"

``f"{id}-rt-cam"`` is the one trigger of a trace.  The browser writes it whenever the
camera comes to rest, the canvas is resized, the configuration changes or one of the
``refresh`` inputs changes (cut planes, hidden cells: what else the picture depends on):
{position, focalPoint, viewUp, viewAngle, parallel, parallelScale, w, h (canvas pixels),
key, seq, page}.  ``seq`` counts the requests of one page load (``page``), so the server
can tell which is newest.

Why not a vtk.js actor: dash-vtk 0.0.9 exposes no way to add a textured, depth-writing
quad, and vtk.js freezes its objects, so the picture cannot be slipped into a render
pass.  The interactor's Render event fires right after every pass has run, in the same
JavaScript task, which is early enough: the frame has not been presented yet and the
depth buffer still holds what vtk.js drew.  The GL state touched is saved and restored.
Needs WebGL 2 (what vtk.js itself uses when the browser has it).
"""
from __future__ import annotations

import base64
import threading
import time
from typing import Callable, Dict, Iterable, Optional, Sequence, Tuple

import numpy as np

from . import raytrace
from .colors import GEOMETRY, OUTLINE, hex_rgb

FIRST_PIXELS = 0.6e6           # rays of the first picture of a model (speed not yet known)
QUICK_SECONDS = 0.35           # what the picture shown at once may cost ...
FINE_SECONDS = 3.0             # ... and the finer one that follows when the camera stays put
MIN_PIXELS, MAX_QUICK, MAX_FINE = 0.25e6, 4.0e6, 10.0e6


# =============================================================================== pictures
class Latest:
    """"Is my request still the newest?" for requests that supersede each other.

        superseded = latest("mv", cam)               # at the start of a request
        ...                                          # superseded() is True once a newer one came in

    Requests carry the browser's own counter (``seq``), because Dash sends them in
    parallel and they can reach their threads out of order: one that arrives after a
    newer one is superseded from the start.  The counter starts again with every page
    load, so the key must say which page is asking (``latest`` below does)."""

    def __init__(self, keep: int = 256):
        self._top: Dict[str, float] = {}
        self._lock = threading.Lock()
        self._keep = keep

    def take(self, key: str, seq: float) -> Callable[[], bool]:
        with self._lock:
            if seq < self._top.get(key, float("-inf")):
                return lambda: True
            self._top.pop(key, None)                     # (newest key last)
            self._top[key] = seq
            while len(self._top) > self._keep:           # pages long gone
                self._top.pop(next(iter(self._top)))
        return lambda: self._top.get(key) != seq


LATEST = Latest()


def latest(id: str, cam: dict) -> Callable[[], bool]:
    """``cancel`` for the request ``cam`` of the view with stores ``id``: true once the
    same page has asked that view for a newer picture."""
    return LATEST.take(f"{id}:{cam.get('page', '')}", cam.get("seq", 0))


def data_url(png: bytes) -> str:
    """PNG bytes as a data: URL."""
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def plan(w: int, h: int, quick: float, fine: float, fine_pass: bool = False):
    """How to trace a ``w`` x ``h`` canvas with ``quick`` / ``fine`` rays to spend.

    Returns (trace width, trace height, halve, more): the quick picture has at most the
    canvas's own pixels; the fine one twice as many each way when that is affordable
    (``halve``: averaged back 2 x 2, which smooths every edge), else as many as the canvas.
    ``more``: a fine picture would look better than this one."""
    w, h = max(int(w), 1), max(int(h), 1)
    n = float(w * h)
    q1 = min(1.0, (quick / n) ** 0.5)
    q2 = (fine / n) ** 0.5
    q2 = 2.0 if q2 >= 2.0 else (1.0 if q2 >= 1.0 else q2)
    better = q2 >= 1.3 * q1
    if not fine_pass or not better:
        return max(int(round(w * q1)), 1), max(int(round(h * q1)), 1), False, better
    if q2 == 2.0:
        return 2 * w, 2 * h, True, False
    return max(int(round(w * q2)), 1), max(int(round(h * q2)), 1), False, False


class RayPicture:
    """A deck ready to be traced for one view.

    ``lo``, ``hi``: the box rays are kept in (the scene's geometry box, so mesh and traced
    views show the same extent).  ``color_of(cell id) -> "#rrggbb"``.

    Two pictures per camera: a quick one sized so it takes about ``QUICK_SECONDS`` on this
    machine with this model (the tracer's speed is measured as it goes), then, if the
    camera stays where it is, a fine one (the browser asks for it: ``cam["pass"] == 2``)
    at full canvas resolution, or at twice that averaged down when it is affordable."""

    def __init__(self, model, lo, hi, color_of: Callable[[int], str]):
        self.tracer = raytrace.Tracer(model)
        self.lo, self.hi = np.asarray(lo, float), np.asarray(hi, float)
        cells = self.tracer.c.cells
        self.colors = np.array([hex_rgb(color_of(c.id)) for c in cells] or [(0, 0, 0)], np.uint8)
        self.rate: Optional[float] = None               # rays per second, measured
        self.last: Optional[raytrace.Frame] = None      # for read-outs under the pointer

    @property
    def skipped(self) -> Dict[int, str]:
        return self.tracer.skipped

    def budgets(self) -> Tuple[float, float]:
        """Rays to spend on the quick and on the fine picture."""
        if self.rate is None:
            return FIRST_PIXELS, 4 * FIRST_PIXELS
        quick = float(np.clip(self.rate * QUICK_SECONDS, MIN_PIXELS, MAX_QUICK))
        return quick, float(np.clip(self.rate * FINE_SECONDS, quick, MAX_FINE))

    def shot(self, cam: dict, view_id: str, planes: Sequence = (), hidden: Iterable[int] = (),
             style: str = "solid", show_void: bool = True, bias: float = 0.0,
             cancel: Optional[Callable[[], bool]] = None) -> dict:
        """The picture for the browser's camera ``cam`` (what ``RT_JS`` published).

        ``planes`` [(n, d)]: what is kept is n . x <= d of each.  ``hidden``: cell ids not
        drawn.  ``style`` "solid": the geometry itself, opaque.  "overlay": reference
        geometry over results -- faces see-through in one colour, cut faces clear, outlines
        opaque, all ``bias`` nearer the camera so they win over the faces they lie on.
        "ghost": the geometry with fog -- grey, half see-through, outlines opaque (only
        those hide the fog behind them).  Raises ``raytrace.Cancelled`` when ``cancel()`` turns true while tracing."""
        t0 = time.perf_counter()
        fine = int(cam.get("pass", 1)) >= 2
        w, h, halve, more = plan(cam["w"], cam["h"], *self.budgets(), fine_pass=fine)
        camera = raytrace.Camera.from_dict(cam)
        vis, hide = self.tracer.flags(hidden, show_void=show_void)
        frame = self.tracer.render(camera, w, h, box=(self.lo, self.hi), planes=planes,
                                   visible=vis, hide=hide, cancel=cancel)
        self.last = frame
        sh = raytrace.shade(frame, self.colors, style=style, outline=hex_rgb(OUTLINE),
                            flat=hex_rgb(GEOMETRY), width=2 if halve else 1)
        if halve:
            sh = sh.halved()
        aux, z0, z1 = sh.aux()
        color, aux = raytrace.png_rgb(sh.rgb), raytrace.png_rgb(aux)
        sec = time.perf_counter() - t0
        rate = w * h / max(sec, 1e-3)
        self.rate = rate if self.rate is None else 0.5 * (self.rate + rate)
        took = f"{sec:.2f} s" if sec >= 0.095 else f"{sec * 1e3:.0f} ms"
        return {"view": view_id, "key": cam.get("key"), "cam": cam,
                "w": int(sh.alpha.shape[1]), "h": int(sh.alpha.shape[0]),
                "z0": z0, "z1": z1, "color": data_url(color), "aux": data_url(aux),
                "solid": bool(sh.solid), "bias": 0.0 if sh.solid else float(bias),
                "more": bool(more), "rays": [w, h], "hits": int(frame.hit.sum()),
                "seconds": round(sec, 3),
                "note": f"ray traced · {w}×{h}" + (" ↓2" if halve else "") + f" · {took}"}

    def probe(self, u: float, v: float):
        """What the last picture shows at (u, v) in [0, 1] from its top-left corner:
        (cell id, point (3,)) or None."""
        f = self.last
        if f is None or not (0 <= u < 1 and 0 <= v < 1):
            return None
        i, j = int(v * f.height), int(u * f.width)
        if f.index[i, j] < 0:
            return None
        pos, fwd, right, up = f.camera.basis(f.width / f.height)     # that pixel's ray
        off = (2.0 * (j + 0.5) / f.width - 1.0) * right + (1.0 - 2.0 * (i + 0.5) / f.height) * up
        if f.camera.parallel:
            o, d = pos + off, fwd
        else:
            o, d = pos, (fwd + off) / np.linalg.norm(fwd + off)
        return int(f.cell[i, j]), o + f.t[i, j] * d


def failed(view_id: str, cam: Optional[dict], why: str) -> dict:
    """A picture message that only carries a note (shown in the badge)."""
    return {"view": view_id, "key": (cam or {}).get("key"), "cam": cam, "error": str(why)}


# =============================================================================== browser side
# One compositor per page (window.__mvRT), any number of views.
RT_JS = r"""
(function () {
  if (window.__mvRT) { return; }
  var RT = window.__mvRT = {views: {}, seq: 0, delay: 170, fineDelay: 260,
                            page: Math.random().toString(36).slice(2)};   // this page load
  var VS = "#version 300 es\nin vec2 p;\nout vec2 uv;\n" +
           "void main() { uv = 0.5 * (p + 1.0); gl_Position = vec4(p, 0.0, 1.0); }";
  var FS = ["#version 300 es", "precision highp float;",
    "uniform sampler2D uC;", "uniform sampler2D uA;",
    "uniform vec4 uZ;",      // picture z0, z1 (depth along the view axis), camera near, far
    "uniform vec2 uO;",      // 1 = perspective; how much nearer the picture is drawn
    "uniform float uM;",     // 0: colour; 1: depth as vtk.js's opaque z-buffer pass writes it
    "in vec2 uv;", "out vec4 o;",
    "void main() {",
    "  vec2 t = vec2(uv.x, 1.0 - uv.y);",
    "  vec4 a = texture(uA, t);",
    "  if (a.b <= 0.0) { discard; }",
    "  float q = (floor(a.r * 255.0 + 0.5) * 256.0 + floor(a.g * 255.0 + 0.5)) / 65535.0;",
    "  float z = uZ.x + q * (uZ.y - uZ.x) - uO.y;",
    "  float n = uZ.z, f = uZ.w;",
    "  float d = uO.x > 0.5 ? f * (z - n) / (max(z, 1e-30) * (f - n)) : (z - n) / (f - n);",
    "  d = clamp(d, 0.0, 0.9999999);",
    "  gl_FragDepth = d;",
    "  if (uM > 0.5) {",      // only what hides what is behind it: solid pixels, outlines
    "    if (a.b < 0.7) { discard; }",
    "    float iz = floor(d * 65535.0 + 0.1);",
    "    o = vec4(floor(iz / 256.0) / 255.0, mod(iz, 256.0) / 255.0, 0.0, 1.0);",
    "  } else {",
    "    o = vec4(texture(uC, t).rgb, a.b);",
    "  }",
    "}"].join("\n");

  var viewOf = function (el) {
    var key = Object.keys(el).filter(function (k) {
      return k.indexOf("__reactFiber$") === 0 || k.indexOf("__reactInternalInstance$") === 0; })[0];
    for (var f = key ? el[key] : null; f; f = f["return"]) {
      var s = f.stateNode;
      if (s && s.camera && s.renderWindow && s.openglRenderWindow && s.interactor) { return s; }
    }
    return null;
  };
  var near = function (a, b) { return Math.abs(a - b) <= 1e-9 * (1 + Math.abs(a) + Math.abs(b)); };
  var near3 = function (a, b) { return near(a[0], b[0]) && near(a[1], b[1]) && near(a[2], b[2]); };
  var camOf = function (S) {
    var c = S.v.camera, gl = S.gl;
    return {position: Array.prototype.slice.call(c.getPosition()),
            focalPoint: Array.prototype.slice.call(c.getFocalPoint()),
            viewUp: Array.prototype.slice.call(c.getViewUp()),
            viewAngle: c.getViewAngle(), parallel: !!c.getParallelProjection(),
            parallelScale: c.getParallelScale(),
            w: gl.drawingBufferWidth, h: gl.drawingBufferHeight};
  };
  var same = function (a, b) {
    return !!a && !!b && a.w === b.w && a.h === b.h && a.parallel === b.parallel &&
      near3(a.position, b.position) && near3(a.focalPoint, b.focalPoint) &&
      near3(a.viewUp, b.viewUp) && near(a.viewAngle, b.viewAngle) &&
      near(a.parallelScale, b.parallelScale);
  };
  // the picture in hand is for the camera on screen
  var fits = function (S) {
    return !!(S.on && S.v && S.pic && S.pic.key === S.key && same(S.pic.cam, camOf(S)));
  };
  var badge = function (S, text) {
    var el = document.querySelector('.rt-badge[data-view="' + S.view + '"]');
    if (!el) { return; }
    if (text === undefined) {
      text = !S.on ? "" : (S.unsupported ? "ray tracing needs WebGL 2 in this browser" :
             (S.error ? "ray trace: " + S.error :
              (S.pending ? S.waitText || "" : (S.pic && S.pic.note) || "")));
    }
    el.textContent = text;
    el.style.display = text ? "block" : "none";
  };
  var render = function (S) {
    if (S.v && S.v.renderWindow) { S.v.renderWindow.render(); }
  };
  var again = function (S) {
    if (S.again) { return; }
    S.again = setTimeout(function () { S.again = null; render(S); }, 0);
  };
  // stand-in layers: on screen exactly when no picture fits; true if anything changed
  var standins = function (S) {
    if (!S.v || !S.v.renderer) { return false; }
    var hide = fits(S), ids = S.standins || [], changed = false;
    S.v.renderer.getActors().forEach(function (a) {
      var r = a.get ? a.get("representationId") : null;
      if (!r || ids.indexOf(r.representationId) < 0) { return; }
      if (hide && a.getVisibility()) {
        a.setVisibility(false); changed = true;
        if (S.hid.indexOf(a) < 0) { S.hid.push(a); }
      }
      else if (!hide && S.hid.indexOf(a) >= 0) {
        S.hid.splice(S.hid.indexOf(a), 1); a.setVisibility(true); changed = true;
      }
    });
    return changed;
  };
  var publish = function (S) {
    if (!S.on || !S.v || !S.gl) { return; }
    var c = camOf(S);
    if (c.w < 2 || c.h < 2) { return; }                      // hidden tab
    if (!S.stale && (fits(S) || same(S.asked, c))) { return; }
    ask(S, c, 1);
  };
  // send a request: pass 1 = the quick picture, 2 = the fine one for the same camera
  var ask = function (S, c, pass) {
    c.seq = ++RT.seq; c.page = RT.page; c.key = S.key;
    c.dpr = window.devicePixelRatio || 1; c.pass = pass;
    S.asked = c; S.stale = false; S.error = null;
    S.pending = Date.now(); S.waitText = "";
    clearTimeout(S.waitTimer); clearTimeout(S.fineTimer);
    S.waitTimer = setTimeout(function () {
      if (!S.pending) { return; }
      if (pass > 1) { S.waitText = ((S.pic && S.pic.note) || "") + " · refining…"; badge(S); return; }
      S.waitText = "tracing…"; badge(S);
      S.waitTimer = setTimeout(function () {
        if (S.pending && !RT.got) {
          S.waitText = "tracing… (the first picture compiles the tracer)"; badge(S);
        }
      }, 2500);
    }, 350);
    window.dash_clientside.set_props(S.store + "-rt-cam", {data: c});
  };
  // the camera stayed where the quick picture was taken: ask for the fine one
  var refine = function (S, pic) {
    clearTimeout(S.fineTimer);
    if (!pic.more) { return; }
    S.fineTimer = setTimeout(function () {
      if (S.on && S.pic === pic && !S.pending && !S.stale && S.v && fits(S)) { ask(S, camOf(S), 2); }
    }, RT.fineDelay);
  };
  var moved = function (S) {
    if (!S.on) { return; }
    standins(S);
    clearTimeout(S.timer);
    S.timer = setTimeout(function () { publish(S); }, RT.delay);
  };

  var compile = function (gl, type, src) {
    var sh = gl.createShader(type);
    gl.shaderSource(sh, src); gl.compileShader(sh);
    if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) { throw new Error(gl.getShaderInfoLog(sh)); }
    return sh;
  };
  var texture = function (gl, bitmap, filter) {
    var t = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, t);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, bitmap);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, filter);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, filter);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    return t;
  };
  // Draw the picture.  mode "color": into the framebuffer vtk.js is drawing (the canvas),
  // depth-tested against what it drew; "depth": its depth, encoded as vtk.js's opaque
  // z-buffer pass encodes it, into that pass's framebuffer ``fb`` (the one volume mappers
  // read to stop their rays).  Every piece of GL state touched is put back: vtk.js caches
  // some of it (the bound program) and assumes the rest.
  var draw = function (S, mode, fb) {
    var gl = S.gl, p = S.pic, G = S.glres, P = WebGL2RenderingContext.prototype;
    var sv = {
      prog: gl.getParameter(gl.CURRENT_PROGRAM), vao: gl.getParameter(gl.VERTEX_ARRAY_BINDING),
      buf: gl.getParameter(gl.ARRAY_BUFFER_BINDING), fb: gl.getParameter(gl.FRAMEBUFFER_BINDING),
      unit: gl.getParameter(gl.ACTIVE_TEXTURE), vp: gl.getParameter(gl.VIEWPORT),
      blend: gl.isEnabled(gl.BLEND), depth: gl.isEnabled(gl.DEPTH_TEST),
      cull: gl.isEnabled(gl.CULL_FACE), scissor: gl.isEnabled(gl.SCISSOR_TEST),
      dfunc: gl.getParameter(gl.DEPTH_FUNC), dmask: gl.getParameter(gl.DEPTH_WRITEMASK),
      cmask: gl.getParameter(gl.COLOR_WRITEMASK),
      bs: gl.getParameter(gl.BLEND_SRC_RGB), bd: gl.getParameter(gl.BLEND_DST_RGB),
      bsa: gl.getParameter(gl.BLEND_SRC_ALPHA), bda: gl.getParameter(gl.BLEND_DST_ALPHA),
      flip: gl.getParameter(gl.UNPACK_FLIP_Y_WEBGL),
      pre: gl.getParameter(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL),
      csc: gl.getParameter(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL)
    };
    gl.activeTexture(gl.TEXTURE0); sv.t0 = gl.getParameter(gl.TEXTURE_BINDING_2D);
    gl.activeTexture(gl.TEXTURE1); sv.t1 = gl.getParameter(gl.TEXTURE_BINDING_2D);
    try {
      if (!G) {
        G = S.glres = {};
        G.prog = gl.createProgram();
        gl.attachShader(G.prog, compile(gl, gl.VERTEX_SHADER, VS));
        gl.attachShader(G.prog, compile(gl, gl.FRAGMENT_SHADER, FS));
        gl.linkProgram(G.prog);
        if (!gl.getProgramParameter(G.prog, gl.LINK_STATUS)) { throw new Error(gl.getProgramInfoLog(G.prog)); }
        G.u = {};
        ["uC", "uA", "uZ", "uO", "uM"].forEach(function (n) { G.u[n] = gl.getUniformLocation(G.prog, n); });
        G.vao = gl.createVertexArray();
        gl.bindVertexArray(G.vao);
        G.buf = gl.createBuffer();
        gl.bindBuffer(gl.ARRAY_BUFFER, G.buf);
        gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
        var loc = gl.getAttribLocation(G.prog, "p");
        gl.enableVertexAttribArray(loc);
        gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
      }
      if (G.of !== p) {                                  // a new picture: (re)load its textures
        gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
        gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
        gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL, gl.NONE);
        if (G.tc) { gl.deleteTexture(G.tc); gl.deleteTexture(G.ta); }
        gl.activeTexture(gl.TEXTURE0);
        G.tc = texture(gl, p.color, (p.w === p.cam.w && p.h === p.cam.h) ? gl.NEAREST : gl.LINEAR);
        // (depth and alpha are never interpolated: a blend of two depths is neither)
        G.ta = texture(gl, p.aux, gl.NEAREST);
        G.of = p;
      }
      var cr = S.v.camera.getClippingRange(), depth = mode === "depth";
      P.bindFramebuffer.call(gl, gl.FRAMEBUFFER, depth ? fb : (mode === "late" ? null : sv.fb));
      gl.viewport(0, 0, gl.drawingBufferWidth, gl.drawingBufferHeight);
      gl.disable(gl.CULL_FACE); gl.disable(gl.SCISSOR_TEST);
      gl.enable(gl.DEPTH_TEST); gl.depthFunc(gl.LEQUAL);
      gl.colorMask(true, true, true, true);
      if (depth) {                                       // nearest wins, through the depth test
        gl.depthMask(true); gl.disable(gl.BLEND);
      } else {
        // a solid picture hides what is behind it; a see-through one only tints it
        gl.depthMask(!!p.solid);
        gl.enable(gl.BLEND);                             // edge pixels are partly covered
        gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
      }
      gl.useProgram(G.prog);
      gl.bindVertexArray(G.vao);
      gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, G.tc); gl.uniform1i(G.u.uC, 0);
      gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, G.ta); gl.uniform1i(G.u.uA, 1);
      gl.uniform4f(G.u.uZ, p.z0, p.z1, cr[0], cr[1]);
      gl.uniform2f(G.u.uO, p.cam.parallel ? 0 : 1, p.bias || 0);
      gl.uniform1f(G.u.uM, depth ? 1 : 0);
      P.drawArrays.call(gl, gl.TRIANGLES, 0, 3);
      if (depth) { S.depthDrawn = (S.depthDrawn || 0) + 1; }
      else { S.drawn = (S.drawn || 0) + 1; S.drawnAt = mode; }
    } catch (e) {
      S.error = String(e && e.message || e); S.glres = null;
      if (window.console) { console.warn("mcnpviz ray-trace overlay:", e); }
    }
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, sv.flip);
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, sv.pre);
    gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL, sv.csc);
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, sv.t0);
    gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, sv.t1);
    gl.activeTexture(sv.unit);
    gl.bindVertexArray(sv.vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, sv.buf);
    gl.useProgram(sv.prog);
    P.bindFramebuffer.call(gl, gl.FRAMEBUFFER, sv.fb);
    gl.viewport(sv.vp[0], sv.vp[1], sv.vp[2], sv.vp[3]);
    if (sv.blend) { gl.enable(gl.BLEND); } else { gl.disable(gl.BLEND); }
    if (sv.depth) { gl.enable(gl.DEPTH_TEST); } else { gl.disable(gl.DEPTH_TEST); }
    if (sv.cull) { gl.enable(gl.CULL_FACE); } else { gl.disable(gl.CULL_FACE); }
    if (sv.scissor) { gl.enable(gl.SCISSOR_TEST); } else { gl.disable(gl.SCISSOR_TEST); }
    gl.depthFunc(sv.dfunc); gl.depthMask(sv.dmask);
    gl.colorMask(sv.cmask[0], sv.cmask[1], sv.cmask[2], sv.cmask[3]);
    gl.blendFuncSeparate(sv.bs, sv.bd, sv.bsa, sv.bda);
  };
  var showing = function (S) { return S.on && fits(S) && !S.error; };
  // after every vtk.js render
  var compose = function (S) {
    if (!S.gl || !S.v) { return; }
    var gl = S.gl;
    if (S.cw !== gl.drawingBufferWidth || S.ch !== gl.drawingBufferHeight) {
      S.cw = gl.drawingBufferWidth; S.ch = gl.drawingBufferHeight;
      moved(S);                                              // resized: ask again
    }
    if (standins(S)) { again(S); }                           // this frame had them wrong
    // no translucent actors and no volumes this frame: the colour goes in last
    if (!S.colored && showing(S)) { draw(S, "late"); }
    S.colored = false;
    if (S.pass && showing(S) && volumes(S)) { S.pass.fp.requestDepth(); }   // next frame
  };
  var volumes = function (S) {
    try { return S.v.renderer.getVolumes().some(function (v) { return v.getVisibility(); }); }
    catch (e) { return false; }
  };

  // The picture as part of vtk.js's own frame.  vtk.js's forward pass renders, per
  // renderer: opaque depth into an off-screen buffer (when there are volumes), then the
  // camera, opaque, translucent and volume passes.  Volume mappers (fog) stop each ray at
  // the depth in that buffer.  So the picture's depth goes into that buffer after vtk.js's
  // opaque geometry has (fog behind a traced cell is hidden, fog in front of it tints it),
  // and its colour into the canvas after the opaque pass (translucent cells and fog are
  // blended over it as over any opaque actor).  vtk.js's objects are frozen, so the hook
  // is on the WebGL context: the pass's current operation says where the frame is.
  var hookPass = function (S) {
    var rw = S.v.openglRenderWindow, gl = S.gl;
    var passes = rw.getRenderPasses ? rw.getRenderPasses() : null, fp = passes && passes[0];
    if (!fp || typeof fp.getCurrentOperation !== "function" ||
        typeof fp.getFramebuffer !== "function" || typeof fp.requestDepth !== "function") {
      return null;
    }
    var bindFB = gl.bindFramebuffer, dA = gl.drawArrays, dE = gl.drawElements, busy = false;
    var guard = function (f) {
      if (busy) { return; }
      busy = true;
      try { f(); } catch (e) { S.error = String(e && e.message || e); }
      busy = false;
    };
    gl.bindFramebuffer = function (target, fb) {
      if (!busy && showing(S) && fp.getCurrentOperation() === "opaqueZBufferPass") {
        var z = fp.getFramebuffer(), zgl = z && z.getGLFramebuffer && z.getGLFramebuffer();
        if (zgl && fb !== zgl && bindFB && gl.getParameter(gl.FRAMEBUFFER_BINDING) === zgl) {
          guard(function () { draw(S, "depth", zgl); });     // leaving it: add the picture
        }
      }
      return bindFB.apply(gl, arguments);
    };
    var before = function () {
      if (busy || S.colored || !showing(S)) { return; }
      var op = fp.getCurrentOperation();
      // (vtk.js's picking renders the same passes into its own framebuffer: not there)
      if ((op === "translucentPass" || op === "volumePass") &&
          gl.getParameter(gl.FRAMEBUFFER_BINDING) === null) {
        S.colored = true;
        guard(function () { draw(S, "color"); });
      }
    };
    gl.drawArrays = function () { before(); return dA.apply(gl, arguments); };
    gl.drawElements = function () { before(); return dE.apply(gl, arguments); };
    return {fp: fp, unsubscribe: function () {
      delete gl.bindFramebuffer; delete gl.drawArrays; delete gl.drawElements;
      S.pass = null;
    }};
  };
  var unhook = function (S) {
    (S.subs || []).forEach(function (s) { try { s.unsubscribe(); } catch (e) { /* gone */ } });
    S.subs = []; S.v = null; S.gl = null; S.glres = null; S.hid = []; S.pass = null;
  };
  var hook = function (S) {
    var el = document.getElementById(S.view), v = el ? viewOf(el) : null;
    if (!v) { return false; }
    if (S.v === v) { return true; }
    unhook(S);
    var gl = v.openglRenderWindow.getContext ? v.openglRenderWindow.getContext() : null;
    if (!gl || typeof WebGL2RenderingContext === "undefined" ||
        !(gl instanceof WebGL2RenderingContext)) { S.unsupported = true; badge(S); return false; }
    S.unsupported = false; S.v = v; S.gl = gl;
    S.subs = [v.camera.onModified(function () { moved(S); }),
              v.interactor.onRenderEvent(function () { compose(S); })];
    try { S.pass = hookPass(S); } catch (e) { S.pass = null; }
    if (S.pass) { S.subs.push(S.pass); }
    // What is under the pointer: vtk.js cannot pick a picture, so while a solid one is
    // showing the pointer's place in it goes to the host's hover store ({rt: [u, v]}).
    var cv = gl.canvas, last = 0, timer = null;
    var tell = function (data) {
      if (window.dash_clientside) { window.dash_clientside.set_props(S.store + "-hover", {data: data}); }
    };
    var onMove = function (ev) {
      if (!RT.owns(S.store)) { return; }
      var r = cv.getBoundingClientRect();
      if (!r.width || !r.height) { return; }
      var d = {rt: [(ev.clientX - r.left) / r.width, (ev.clientY - r.top) / r.height], t: Date.now()};
      clearTimeout(timer);
      if (d.t - last > 120) { last = d.t; tell(d); }
      else { timer = setTimeout(function () { last = Date.now(); tell(d); }, 130); }
    };
    var onLeave = function () { clearTimeout(timer); if (RT.owns(S.store)) { tell({t: Date.now()}); } };
    cv.addEventListener("mousemove", onMove);
    cv.addEventListener("mouseleave", onLeave);
    S.subs.push({unsubscribe: function () {
      clearTimeout(timer);
      cv.removeEventListener("mousemove", onMove); cv.removeEventListener("mouseleave", onLeave);
    }});
    return true;
  };
  var bitmap = function (url) {
    var bin = atob(url.slice(url.indexOf(",") + 1)), n = bin.length, a = new Uint8Array(n);
    for (var i = 0; i < n; i++) { a[i] = bin.charCodeAt(i); }
    return createImageBitmap(new Blob([a], {type: "image/png"}),
                             {premultiplyAlpha: "none", colorSpaceConversion: "none"});
  };

  // ---- called from the Dash clientside callbacks
  RT.config = function (cfg) {
    var S = RT.views[cfg.view] = RT.views[cfg.view] || {view: cfg.view, arrive: 0, hid: [], subs: []};
    var key = S.key;
    S.on = !!cfg.on; S.store = cfg.store; S.standins = cfg.standins || []; S.key = cfg.key;
    S.hover = !!cfg.hover;
    if (key !== S.key) { S.pic = null; S.asked = null; S.error = null; }
    if (!S.on) { S.pending = null; clearTimeout(S.timer); }
    S.stale = true;
    if (hook(S)) { standins(S); if (S.on) { moved(S); } render(S); }
    badge(S);
  };
  RT.picture = function (pic) {
    var S = pic && RT.views[pic.view];
    if (!S || pic.key !== S.key) { return; }
    if (S.asked && pic.cam && pic.cam.seq < S.asked.seq) { return; }   // overtaken
    S.pending = null; RT.got = true;
    if (pic.error) { S.error = pic.error; badge(S); return; }
    var mine = ++S.arrive;
    Promise.all([bitmap(pic.color), bitmap(pic.aux)]).then(function (b) {
      if (mine !== S.arrive) { return; }                     // a newer picture came in
      pic.color = b[0]; pic.aux = b[1];
      S.pic = pic; S.error = null;
      if (hook(S)) { standins(S); render(S); }
      badge(S);
      refine(S, pic);
    }, function (e) { S.error = String(e); badge(S); });
  };
  // something the picture depends on changed (cut planes, hidden cells): trace again
  RT.refresh = function (view) {
    var S = RT.views[view];
    if (S && S.on && hook(S)) { S.stale = true; clearTimeout(S.timer); publish(S); }
  };
  // a solid picture of this store's view is on screen and answers the pointer itself
  RT.owns = function (store) {
    return Object.keys(RT.views).some(function (k) {
      var S = RT.views[k];
      return S.store === store && S.on && S.hover && !!S.v && fits(S) && !!S.pic.solid;
    });
  };
  RT.state = function (view) { return RT.views[view]; };     // for tests
  setInterval(function () {                                  // Views mount / change late
    Object.keys(RT.views).forEach(function (k) {
      var S = RT.views[k], had = S.v;
      if (hook(S) && S.v !== had) { standins(S); S.stale = true; if (S.on) { moved(S); } }
    });
  }, 400);
})();
"""

_CONFIG_JS = "function (cfg) {\n" + RT_JS + \
    "\nif (cfg) { window.__mvRT.config(cfg); }\nreturn Date.now();\n}"
_PICTURE_JS = "function (pic) {\n" + RT_JS + \
    "\nif (pic) { window.__mvRT.picture(pic); }\nreturn Date.now();\n}"
_REFRESH_JS = "function () {\n" + RT_JS + \
    "\nvar cfg = arguments[arguments.length - 1];" \
    "\nif (cfg) { window.__mvRT.refresh(cfg.view); }\nreturn Date.now();\n}"


def stores(id):
    """The stores of one ray-traced view (put them anywhere in the layout)."""
    from dash import dcc
    return [dcc.Store(id=f"{id}-rt-{k}") for k in ("cfg", "cam", "pic", "ok", "shown", "poke")]


def badge(view_id, style=None):
    """A one-line note in the view's bottom-right corner ("ray traced · 0.2 s",
    "tracing…"); put it in the same positioned box as the view."""
    from dash import html
    from .scene import THEME
    return html.Div(className="rt-badge", **{"data-view": view_id},
                    style={"position": "absolute", "right": "12px", "bottom": "8px",
                           "zIndex": 2, "display": "none", "pointerEvents": "none",
                           "fontSize": "12px", "padding": "1px 6px",
                           "background": THEME["legend_bg"], "color": THEME["font"],
                           "fontFamily": THEME["family"],
                           "fontVariantNumeric": "tabular-nums", **(style or {})})


def config(id, view_id, on, standins: Sequence[str] = (), key=None, hover=False) -> dict:
    """The value of the ``f"{id}-rt-cfg"`` store.  ``standins``: ids of the
    GeometryRepresentations that show while there is no picture for the camera.
    ``key``: changes when another model is shown (pictures of the old one are dropped).
    ``hover``: while a solid picture shows, write the pointer's place in it to the store
    ``f"{id}-hover"`` as {"rt": [u, v]} (fractions from the top-left corner; see
    ``RayPicture.probe``): vtk.js's own picking cannot see a picture."""
    return {"store": id, "view": view_id, "on": bool(on), "standins": list(standins),
            "key": key, "hover": bool(hover)}


def register(app, id, refresh=()):
    """The browser side: apply configurations, show pictures, and ask for a new picture
    when one of the ``refresh`` inputs (dash ``Input``s) changes."""
    from dash import Input, Output, State
    app.clientside_callback(_CONFIG_JS, Output(f"{id}-rt-ok", "data"),
                            Input(f"{id}-rt-cfg", "data"))
    app.clientside_callback(_PICTURE_JS, Output(f"{id}-rt-shown", "data"),
                            Input(f"{id}-rt-pic", "data"))
    if refresh:
        app.clientside_callback(_REFRESH_JS, Output(f"{id}-rt-poke", "data"), *refresh,
                                State(f"{id}-rt-cfg", "data"), prevent_initial_call=True)
