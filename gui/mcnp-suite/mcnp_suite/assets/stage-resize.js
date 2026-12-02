/* Keeps the plotter and the editor drawn at their box size.
 *
 * vtk.js and CodeMirror measure themselves on window "resize", but the boxes also change
 * size when a tab panel folds or opens, the project drawer opens, or a splitter moves.
 * A ResizeObserver on the plotter (and each of its views: Model / Results / Weight windows)
 * and on the editor sends one "resize" once a change settles.
 * vtk.js's cube axes keep the label size of the last camera move, so the labels grew
 * or shrank with the box until the model was turned: after a resize each 3-D view renders
 * once (the axes learn the new size), its camera is marked modified (the labels are rebuilt
 * at that size) and it renders again. */
(function () {
  var SETTLE_MS = 120;
  var timer = null;
  var sizes = new WeakMap();

  function viewOf(el) {
    var nodes = [el].concat(Array.prototype.slice.call(el.querySelectorAll("*")));
    for (var i = 0; i < nodes.length; i++) {
      var k = Object.keys(nodes[i]).filter(function (k) {
        return k.indexOf("__reactFiber$") === 0; })[0];
      for (var f = k ? nodes[i][k] : null; f; f = f["return"]) {
        var s = f.stateNode;
        if (s && s.camera && s.renderer && s.renderWindow) { return s; }
      }
    }
    return null;
  }

  function views() {
    var out = [];
    document.querySelectorAll(".stage canvas").forEach(function (c) {
      if (!c.offsetWidth || !c.offsetHeight) { return; }
      var host = c.parentElement && c.parentElement.parentElement || c;
      var v = viewOf(host);
      if (v && out.indexOf(v) < 0) { out.push(v); }
    });
    return out;
  }

  function redrawAxes() {
    views().forEach(function (v) {
      try {
        v.renderWindow.render();
        var cam = v.renderer.getActiveCamera();
        if (cam) { cam.modified(); }
        v.renderWindow.render();
      } catch (e) { /* a view being torn down */ }
    });
  }

  function settle() {
    clearTimeout(timer);
    timer = setTimeout(function () {
      window.dispatchEvent(new Event("resize"));
      requestAnimationFrame(function () { requestAnimationFrame(redrawAxes); });
    }, SETTLE_MS);
  }

  if (typeof ResizeObserver === "undefined") { return; }
  var ro = new ResizeObserver(function (entries) {
    var changed = entries.some(function (e) {
      var r = e.contentRect, old = sizes.get(e.target);
      sizes.set(e.target, [r.width, r.height]);
      return !old || Math.abs(old[0] - r.width) > 0.5 || Math.abs(old[1] - r.height) > 0.5;
    });
    if (changed) { settle(); }
  });
  var watched = [];
  function attach() {
    // the plotter's views are display:none when not chosen: showing one changes its size
    ["#workspace > .stage", "#workspace > .editor-pane", "#stage-model", "#stage-results",
     "#stage-ww"].forEach(function (sel) {
      var el = document.querySelector(sel);
      if (el && watched.indexOf(el) < 0) { watched.push(el); ro.observe(el); }
    });
  }
  // the layout is drawn by React after this script runs (and Dash may redraw it)
  new MutationObserver(attach).observe(document.documentElement, {childList: true, subtree: true});
  attach();
})();
