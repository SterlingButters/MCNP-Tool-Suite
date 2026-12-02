/* Drag handles of the three-pane workspace:
 *   #v-splitter (data-axis x)  width of the left half       -> --left-w
 *   #h-splitter (data-axis y)  height of the editor (top left) -> --editor-h
 * Sizes are remembered in localStorage; window "resize" is fired so CodeMirror and the 3-D
 * view re-layout. Double-click resets to half; arrow keys move by 24 px (Shift: 96 px). */
(function () {
  var MIN = {"--left-w": 300, "--editor-h": 120};
  var MIN_OTHER = {"--left-w": 320 + 46, "--editor-h": 160};   // right half + rail; plotter
  var root = document.documentElement;

  function key(v) { return "mcnp-suite.size" + v; }
  function ws() { return document.getElementById("workspace"); }
  function box() { var w = ws(); return w ? w.getBoundingClientRect() : null; }
  function clamp(v, size) {
    var b = box(); if (!b) return size;
    var total = v === "--left-w" ? b.width : b.height;
    return Math.round(Math.max(MIN[v], Math.min(size, total - MIN_OTHER[v])));
  }
  var pending = false;
  function relayout() {
    if (pending) return;
    pending = true;
    requestAnimationFrame(function () { pending = false; window.dispatchEvent(new Event("resize")); });
  }
  function set(v, size, save) {
    size = clamp(v, size);
    root.style.setProperty(v, size + "px");
    relayout();
    if (save) { try { localStorage.setItem(key(v), String(size)); } catch (e) { /* private mode */ } }
    return size;
  }
  function reset(v) {
    root.style.removeProperty(v);
    try { localStorage.removeItem(key(v)); } catch (e) { /* no storage */ }
    relayout();
  }
  function current(v) {
    var pane = document.querySelector("#workspace > .editor-pane");
    if (pane && !pane.offsetWidth) pane = document.querySelector("#workspace > .stage");
    if (!pane) return 0;                    // (Manual tab: the editor is hidden)
    var r = pane.getBoundingClientRect();
    return v === "--left-w" ? r.width : r.height;
  }

  ["--left-w", "--editor-h"].forEach(function (v) {
    try {
      var saved = parseInt(localStorage.getItem(key(v)), 10);
      if (saved > 0) root.style.setProperty(v, saved + "px");
    } catch (e) { /* no storage */ }
  });

  /* The browser's PDF viewer (Manual tab) re-lays out all its pages on every size change,
   * which made the handles lag: while a handle is dragged the viewer keeps its size (and
   * is clipped by its box), and takes the new size once on release. */
  function freeze(on) {
    document.querySelectorAll("iframe.man-pdf").forEach(function (f) {
      if (on && f.offsetWidth) {
        f.style.width = f.offsetWidth + "px"; f.style.height = f.offsetHeight + "px";
        f.style.flex = "none";
      } else { f.style.width = ""; f.style.height = ""; f.style.flex = ""; }
    });
  }

  var drag = null;
  document.addEventListener("pointerdown", function (ev) {
    var h = ev.target.closest && ev.target.closest(".splitter");
    if (!h || ev.button !== 0) return;
    var b = box(); if (!b) return;
    drag = {h: h, v: h.dataset.var, axis: h.dataset.axis, origin: h.dataset.axis === "x" ? b.left : b.top};
    h.classList.add("dragging");
    document.body.classList.add("resizing", "resizing-" + drag.axis);
    freeze(true);
    try { h.setPointerCapture(ev.pointerId); } catch (e) { /* old browsers */ }
    ev.preventDefault();
  });
  document.addEventListener("pointermove", function (ev) {
    if (!drag) return;
    set(drag.v, (drag.axis === "x" ? ev.clientX : ev.clientY) - drag.origin, false);
  });
  function end() {
    if (!drag) return;
    drag.h.classList.remove("dragging");
    document.body.classList.remove("resizing", "resizing-x", "resizing-y");
    set(drag.v, current(drag.v), true);
    freeze(false);
    drag = null;
  }
  document.addEventListener("pointerup", end);
  document.addEventListener("pointercancel", end);
  document.addEventListener("dblclick", function (ev) {
    var h = ev.target.closest && ev.target.closest(".splitter");
    if (h) reset(h.dataset.var);
  });
  document.addEventListener("keydown", function (ev) {
    var h = ev.target;
    if (!(h.classList && h.classList.contains("splitter"))) return;
    var v = h.dataset.var, step = ev.shiftKey ? 96 : 24, now = current(v);
    var back = h.dataset.axis === "x" ? "ArrowLeft" : "ArrowUp";
    var fwd = h.dataset.axis === "x" ? "ArrowRight" : "ArrowDown";
    if (ev.key === fwd) { set(v, now + step, true); ev.preventDefault(); }
    else if (ev.key === back) { set(v, now - step, true); ev.preventDefault(); }
    else if (ev.key === "Home") { reset(v); ev.preventDefault(); }
  });
  // keep saved sizes valid when the window shrinks
  window.addEventListener("resize", function () {
    if (drag) return;
    ["--left-w", "--editor-h"].forEach(function (v) {
      var s = parseInt(getComputedStyle(root).getPropertyValue(v), 10);
      if (s > 0 && clamp(v, s) !== s) root.style.setProperty(v, clamp(v, s) + "px");
    });
  });
})();
