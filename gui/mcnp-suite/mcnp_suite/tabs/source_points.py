"""Source particles in the plotter.

The plotter's toolbar has a **Source** switch and a count. With it on, the deck's first N
source particles are drawn as points coloured by energy, clipped by the cut planes like the
geometry, over Solids or Ray trace:

1. at once, the suite's own sample of the SDEF (``srcsample``: MCNP's distributions, not
   its points), then
2. MCNP's own points, when an MCNP executable is known (``srcrun``: the deck run with only
   its source sampled; histories 1 … N, so exactly what the full run starts with).

The read-out at the top left says which of the two is on screen. Where MCNP is (and its
DATAPATH and environment) is set in the Run tab, kept in the user library's settings.json.
"""
from __future__ import annotations

import hashlib
import os
from typing import Optional

import numpy as np
from dash import Input, Output, State, callback, dcc, html, no_update
from dash.exceptions import PreventUpdate

from .. import jobs
from ..source import mcnp_sample, sampling
from ..ui.widgets import HIDE

VIEW_ID = "geo-view"
LAYER_KEY = "src"
DEFAULT_N, MAX_N = 1000, 100_000
SAMPLES = jobs.Store(8)                 # source samples apart from the geometry's store
RESULTS = {}                            # deck hash -> finished state (the last few)


SEE_THROUGH = 0.28                      # the solids' opacity while the points are shown


def _surf_props(opacity):
    from mcnpviz.scene import surface_property
    return ({**surface_property(), "opacity": opacity},
            {**surface_property(0.6, 0.45, 0.0), "opacity": opacity})


def see_through(layers, on: bool):
    """The view's layers with the solids (surf, caps) see-through when the source is on."""
    if not on:
        return layers
    surf, caps = _surf_props(SEE_THROUGH)
    for L in layers:
        if L.key == "surf":
            L.property = surf
        elif L.key == "caps":
            L.property = caps
    return layers


def layer():
    """The plotter's layer of source points."""
    from mcnpviz.scene import LayerSpec
    return LayerSpec(LAYER_KEY, "verts",
                     {"pointSize": 3, "lighting": False, "ambient": 1.0, "diffuse": 0.0},
                     actor={"pickable": False})


# ============================================================================ layout
def tools():
    """The toolbar's Source switch and count (Deck view only)."""
    return html.Div([
        dcc.Checklist(id="src-on", value=[], inline=True, className="chips src-switch",
                      persistence=True, persistence_type="local",
                      options=[{"label": "Source", "value": "on",
                                "title": "draw the deck's source particles"}]),
        html.Span(dcc.Input(id="src-n", type="number", value=DEFAULT_N, min=1, max=MAX_N,
                            step=1, debounce=True, className="src-n", persistence=True,
                            persistence_type="local"),
                  title="how many source particles to draw (histories 1 … N)"),
    ], id="src-grp", className="src-grp")


def overlay():
    """The source points' read-out over the plotter."""
    return html.Div(id="src-overlay", className="src-overlay", style=HIDE)


def stores():
    """The source points' stores and poll."""
    return [dcc.Store(id="src-state"), dcc.Store(id="src-job"),
            dcc.Interval(id="src-poll", interval=700, disabled=True)]


# ============================================================================ the work
def _hash(text, n, exe, dp, folder) -> str:
    h = hashlib.sha1()
    for part in (text or "", str(n), exe or "", dp or "", folder or ""):
        h.update(part.encode("utf-8", "replace"))
        h.update(b"\0")
    return h.hexdigest()[:20]


def _state(s: Optional[sampling.SourceSample], origin: str, **kw) -> dict:
    out = {"origin": origin, **kw}
    if s is not None:
        out.update(key=SAMPLES.put(s), n=s.n, notes=list(s.notes),
                   eff=round(float(s.efficiency), 4))
    return out


def _work(job, text, n, folder, exe, datapath):
    """The suite's sample first (``job.partial``), then MCNP's own points."""
    job.partial = None
    try:
        s = sampling.sample(text, n)
        job.partial = _state(s, s.origin)
        if s.origin == "ksrc":                   # the points themselves: nothing to run
            return {**job.partial, "mcnp": "ksrc"}
    except sampling.SourceError as e:
        job.partial = _state(None, "suite", error=str(e))
    except Exception as e:                       # noqa: BLE001 - a bug: say so, keep going
        job.partial = _state(None, "suite", error=f"{type(e).__name__}: {e}")
    job.log("")
    if not exe:
        return {**job.partial, "mcnp": "none"}
    try:
        m = mcnp_sample.run(job, text, n, folder, exe, datapath)
    except sampling.SourceError as e:
        return {**(job.partial or {}), "mcnp": "failed", "mcnp_error": str(e)}
    except FileNotFoundError as e:
        return {**(job.partial or {}), "mcnp": "failed", "mcnp_error": str(e)}
    return {**_state(m, "mcnp", exe=os.path.basename(exe)), "mcnp": "done",
            "first": int(m.nps.min()) if m.n else 0, "last": int(m.nps.max()) if m.n else 0,
            "suite_error": job.partial.get("error")}


def _exe(setting):
    path, how = mcnp_sample.find_mcnp(setting)
    return path, how


def _datapath(setting, xsdir_key):
    if setting:
        return setting
    if os.environ.get("DATAPATH"):
        return None                              # MCNP reads it from the environment
    path = (xsdir_key or {}).get("path")
    return os.path.dirname(path) if path else None


# ============================================================================ drawing
FEW = 32                                # this many distinct points or fewer: drawn as balls
BALL = 240                              # dots on each ball


def _sphere(n: int) -> np.ndarray:
    """n points spread evenly over the unit sphere (a Fibonacci lattice)."""
    k = np.arange(n) + 0.5
    phi = np.arccos(1 - 2 * k / n)
    th = np.pi * (1 + 5 ** 0.5) * k
    return np.c_[np.cos(th) * np.sin(phi), np.sin(th) * np.sin(phi), np.cos(phi)]


def distinct(sample) -> np.ndarray:
    """The sample's distinct positions (to 1e-6 of its extent)."""
    P = np.asarray(sample.xyz, float)
    P = P[np.isfinite(P).all(axis=1)]
    if not P.size:
        return P
    span = max(float(np.ptp(P, axis=0).max()), 1e-9)
    return np.unique(np.round(P / (span * 1e-6)) * (span * 1e-6), axis=0)


def payload_for(sample: sampling.SourceSample, planes=None, size: float = 0.0):
    """(layer payload, colour map or None, points shown) for a sample, kept where every
    cut plane keeps it (n . x <= d). A source at a few points only (a point source …)
    would be one dot lost in the geometry: each of its points is drawn as a ball of dots
    ``size`` across (a fraction of the view)."""
    from mcnpviz.colors import MASKED, Colormap, hex_rgb
    from mcnpviz.scene import empty_payload, payload
    P = np.asarray(sample.xyz, float)
    keep = np.isfinite(P).all(axis=1)
    for n, d in planes or []:
        keep &= P @ np.asarray(n, float) <= float(d) + 1e-9
    idx = np.flatnonzero(keep)
    if not idx.size:
        return empty_payload("verts", P[0] if P.size else (0, 0, 0)), None, 0
    E = np.asarray(sample.erg, float)
    ok = np.isfinite(E) & (E > 0)
    cmap = None
    if ok.any():
        lo, hi = float(E[ok].min()), float(E[ok].max())
        if hi > lo * (1 + 1e-9):
            cmap = Colormap(lo, hi, log=True, name="Rainbow")
            rgb = cmap.rgb(cmap.index(E))
        else:
            rgb = np.tile(np.array(hex_rgb("#f2a03d"), np.uint8), (P.shape[0], 1))
            cmap = ("single", lo)
    else:
        rgb = np.tile(np.array(hex_rgb("#f2a03d"), np.uint8), (P.shape[0], 1))
    rgb[~ok] = np.array(hex_rgb(MASKED), np.uint8) if ok.any() else rgb[~ok]
    few = distinct(sample)
    if size > 0 and 0 < len(few) <= FEW:          # balls at the few points (kept by the cut)
        ball = _sphere(BALL) * (size / 2)
        pts, cols = [], []
        for q in few:
            near = np.flatnonzero(np.abs(P[idx] - q).max(axis=1) <= 1e-6 * max(size, 1e-9)
                                  + 1e-12)
            if not near.size:
                continue
            c = rgb[idx[near]].astype(float).mean(axis=0).astype(np.uint8)
            pts.append(q + ball)
            cols.append(np.tile(c, (BALL, 1)))
        if pts:
            Q = np.vstack(pts)
            return payload(Q, [np.arange(len(Q)).reshape(-1, 1)], "verts",
                           colors=np.vstack(cols)), cmap, int(idx.size)
    verts = idx.reshape(-1, 1)
    return payload(P, [verts], "verts", colors=rgb[idx]), cmap, int(idx.size)


def _ball_size(v) -> float:
    """A ball's size: 2.5 % of the view's box diagonal."""
    if v is None:
        return 1.0
    return 0.025 * float(np.linalg.norm(v.scene.hi - v.scene.lo))


def _colorbar(cmap):
    if cmap is None:
        return None
    if isinstance(cmap, tuple):
        return html.Div([html.Span(className="src-swatch"), f"{cmap[1]:.4g} MeV"],
                        className="src-cbar-one")
    ticks = cmap.ticks(5)
    return html.Div([
        html.Div(style={"background": cmap.css_gradient().replace("to top", "to right")},
                 className="src-cbar"),
        html.Div([html.Span(lab, style={"left": f"{100 * pos:.1f}%"}) for pos, lab in ticks],
                 className="src-ticks"),
        html.Div("energy (MeV)", className="src-cbar-title"),
    ], className="src-cbar-wrap")


def readout(state: dict, shown: Optional[int], cmap) -> list:
    """The overlay's text: how many, whose points, what MCNP did, notes."""
    st = state or {}
    n = st.get("n")
    kids = []
    head = "Source"
    if n is not None:
        head += f" · {n:,} particle{'s' if n != 1 else ''}"
        if shown is not None and shown != n:
            head += f" ({shown:,} on this side of the cut)"
    kids.append(html.Div(head, className="src-head"))
    origin = st.get("origin")
    if origin == "mcnp":
        a, b = st.get("first"), st.get("last")
        kids.append(html.Div(f"MCNP's own points: histories {a:,}–{b:,} ({st.get('exe')})",
                             className="src-origin mcnp"))
    elif origin == "ksrc":
        kids.append(html.Div("the deck's KSRC points: where the first cycle starts",
                             className="src-origin mcnp"))
    elif origin == "suite" and st.get("key"):
        kids.append(html.Div("the suite's sample of the SDEF (MCNP's distributions, not "
                             "its points)", className="src-origin"))
    if st.get("error") and origin != "mcnp":
        kids.append(html.Div(st["error"], className="src-error"))
    mcnp = st.get("mcnp")
    if mcnp == "running":
        kids.append(html.Div("MCNP is drawing its own points…", className="src-status"))
    elif mcnp == "failed":
        kids.append(html.Div(f"MCNP: {st.get('mcnp_error')}", className="src-error"))
    elif mcnp == "none" and origin == "suite":
        kids.append(html.Div("No MCNP set (Run tab)", className="src-status"))
    cb = _colorbar(cmap) if shown else None
    if cb is not None:
        kids.append(cb)
    eff = st.get("eff")
    if origin == "suite" and eff is not None and eff < 0.999:
        kids.append(html.Div(f"position rejection efficiency {eff:.3g}", className="src-note"))
    for note in (st.get("notes") or [])[:4]:
        kids.append(html.Div(note, className="src-note"))
    return kids


# ============================================================================ callbacks
@callback(Output("src-job", "data"), Output("src-poll", "disabled"),
          Output("src-state", "data"),
          Input("src-on", "value"), Input("src-n", "value"), Input("editor", "value"),
          Input("run-mcnp", "value"), Input("run-datapath", "value"),
          State("editor-file", "data"), State("src-job", "data"),
          State("xsdir-key", "data"), State("src-state", "data"))
def src_start(on, n, text, exe_set, dp_set, efile, old_job, xsdir_key, state):
    """Sample the deck's source (the suite's sampler, or MCNP's own points) when the Source
    toggle is on. (Off, or the points already drawn for this deck: nothing changes.)"""
    if "on" not in (on or []):
        if old_job is None and state == {"on": False}:
            raise PreventUpdate
        jobs.cancel(old_job)
        return None, True, {"on": False}
    try:
        n = int(n or DEFAULT_N)
    except (TypeError, ValueError):
        n = DEFAULT_N
    n = max(1, min(MAX_N, n))
    exe, _how = _exe((exe_set or "").strip())
    dp = _datapath((dp_set or "").strip(), xsdir_key)
    path = (efile or {}).get("path")
    folder = os.path.dirname(path) if path else None
    h = _hash(text, n, exe, dp, folder)
    done = RESULTS.get(h)
    if done is not None and SAMPLES.get(done.get("key")) is not None:
        if old_job is None and state == {**done, "on": True}:
            raise PreventUpdate
        jobs.cancel(old_job)
        return None, True, {**done, "on": True}
    jobs.cancel(old_job)
    jid = jobs.start("srcpts", _work, text or "", n, folder, exe, dp)
    jobs.get(jid).hash = h          # (the job sets its own .partial: no race with it)
    return jid, False, {"on": True, "n": None, "pending": True}


@callback(Output("src-state", "data", allow_duplicate=True),
          Output("src-poll", "disabled", allow_duplicate=True),
          Input("src-poll", "n_intervals"), State("src-job", "data"),
          State("src-state", "data"), prevent_initial_call=True)
def src_poll(_n, jid, state):
    """The sampling's progress; the points when done."""
    job = jobs.get(jid)
    if job is None:
        return no_update, True
    if job.status == "running":
        part = getattr(job, "partial", None)
        if part is None:
            raise PreventUpdate
        new = {**part, "on": True,
               "mcnp": "running" if _mcnp_started(job) else part.get("mcnp")}
        if new == (state or {}):
            raise PreventUpdate
        return new, False
    if job.status == "done":
        res = {**job.result, "on": True}
        RESULTS[getattr(job, "hash", "")] = res
        while len(RESULTS) > 8:
            RESULTS.pop(next(iter(RESULTS)))
        return res, True
    if job.status == "error":
        return {"on": True, "error": job.error, "origin": "suite"}, True
    return no_update, True                                    # cancelled


def _sample(state, show):
    if not (state or {}).get("on") or show != "deck" or state.get("pending"):
        return None
    return SAMPLES.get(state.get("key"))


def _planes(vkey, planes):
    from mcnpviz.cutbar import spec_cuts
    v = jobs.STORE.get(vkey)
    if v is None or not planes or not spec_cuts(planes):
        return v, None
    return v, v.scene.planes(planes)


@callback(Output(f"{VIEW_ID}-{LAYER_KEY}-mesh", "state"),
          Input("src-state", "data"), Input("geo-planes", "data"),
          Input("geo-view-key", "data"), State("geo-show", "value"))
def src_points(state, planes, vkey, show):
    """The points layer (it exists in the Deck view only)."""
    from dash import ctx
    from mcnpviz.scene import empty_payload, state_from_payload
    if (state or {}).get("pending"):
        raise PreventUpdate                   # keep the last points until new ones come
    sample = _sample(state, show)
    if sample is None and ctx.triggered_id != "src-state":
        raise PreventUpdate                   # a new view starts without points
    v, pl = _planes(vkey, planes)
    if sample is None:
        return state_from_payload(empty_payload("verts", v.scene.center if v else
                                                (0, 0, 0)))
    return state_from_payload(payload_for(sample, pl, _ball_size(v))[0])


@callback(Output(f"{VIEW_ID}-surf", "property"), Output(f"{VIEW_ID}-caps", "property"),
          Input("src-on", "value"), State("geo-show", "value"),
          prevent_initial_call=True)
def src_see_through(on, show):
    """With the source on, the deck's solids are see-through, so the points inside
    show (the outlines stay). A view made while it is on starts that way (geo_view),
    so this only follows the switch."""
    if show != "deck":
        raise PreventUpdate
    a = SEE_THROUGH if "on" in (on or []) else 1.0
    return _surf_props(a)


@callback(Output("src-overlay", "children"), Output("src-overlay", "style"),
          Input("src-state", "data"), Input("geo-planes", "data"),
          Input("geo-view-key", "data"), Input("geo-show", "value"), prevent_initial_call=True)
def src_readout(state, planes, vkey, show):
    """What the points show: counts, efficiency, how many in the cut."""
    if not (state or {}).get("on") or show != "deck":
        return [], HIDE
    if state.get("pending"):
        return [html.Div("Source · sampling…", className="src-head")], {}
    sample = SAMPLES.get(state.get("key"))
    if sample is None:
        return readout(state, None, None), {}
    v, pl = _planes(vkey, planes)
    _p, cmap, shown = payload_for(sample, pl)
    kids = readout(state, shown, cmap)
    few = distinct(sample)
    if 0 < len(few) <= FEW:                        # say why there are balls
        where = ("all at (" + ", ".join(f"{x:.4g}" for x in few[0]) + ") cm"
                 if len(few) == 1 else f"at {len(few)} points")
        kids.insert(1, html.Div(f"{where}: drawn as {'a ball' if len(few) == 1 else 'balls'}"
                                f" to be seen", className="src-note"))
    return kids, {}


def _mcnp_started(job) -> bool:
    return any(ln.startswith("running ") for ln in job.lines)
