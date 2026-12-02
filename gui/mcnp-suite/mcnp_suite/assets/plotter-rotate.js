/* Rotating a 3-D view keeps what you are looking at in view.
 *
 * vtk.js turns the camera about the style's centre of rotation, which dash-vtk sets to the
 * focal point only when the camera is reset: after a pan the view turned about a point off
 * screen, and the part being looked at swung away. And a drag turns the camera by the same
 * angle however close it is, so zoomed in, a small drag swept the geometry out of view.
 *
 * So at the start of each drag (before vtk.js sees the button) the view under the pointer
 * turns about its focal point (the centre of the screen), and its rotation factor is the
 * camera's distance over the distance that frames everything (the parallel scale over the
 * framing one for a parallel projection): 1 when the whole model is in view, smaller as
 * you zoom in, never below MIN_FACTOR. */
(function () {
  var MIN_FACTOR = 0.03;

  function viewOf(el) {
    for (var n = el; n && n !== document.body; n = n.parentElement) {
      var k = Object.keys(n).filter(function (k) {
        return k.indexOf("__reactFiber$") === 0; })[0];
      for (var f = k ? n[k] : null; f; f = f["return"]) {
        var s = f.stateNode;
        if (s && s.renderer && s.interactor && s.renderWindow) { return s; }
      }
    }
    return null;
  }

  function factor(renderer, cam) {
    var b = renderer.computeVisiblePropBounds();
    if (!b || !(b[1] >= b[0])) { return 1; }
    var dx = b[1] - b[0], dy = b[3] - b[2], dz = b[5] - b[4];
    var radius = 0.5 * Math.sqrt(dx * dx + dy * dy + dz * dz);
    if (!(radius > 0)) { return 1; }
    var f;
    if (cam.getParallelProjection()) {
      f = cam.getParallelScale() / radius;
    } else {
      var fit = radius / Math.sin(0.5 * cam.getViewAngle() * Math.PI / 180);
      f = cam.getDistance() / fit;
    }
    return Math.max(MIN_FACTOR, Math.min(1, f));
  }

  document.addEventListener("pointerdown", function (e) {
    if (!e.target || !e.target.closest || !e.target.closest(".stage canvas, .stage")) { return; }
    if (e.target.tagName !== "CANVAS") { return; }
    var v = viewOf(e.target);
    if (!v) { return; }
    try {
      var style = v.interactor.getInteractorStyle();
      var cam = v.renderer.getActiveCamera();
      if (!style || !cam) { return; }
      if (style.setCenterOfRotation) { style.setCenterOfRotation(cam.getFocalPoint()); }
      if (style.setRotationFactor) { style.setRotationFactor(factor(v.renderer, cam)); }
    } catch (err) { /* a view being torn down */ }
  }, true);
})();
