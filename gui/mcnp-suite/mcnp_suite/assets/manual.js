/* Manual tab: the MCNP manual drawn by pdf.js in the page itself (no browser PDF viewer in a
 * frame: that one re-laid out every page on each resize, lagged on zoom, swallowed the
 * pointer while the pane handles were dragged, and opened at ~10 pages per screen).
 *
 * - Pages are placeholders of the right size; only those on screen (and one either side)
 *   are drawn, each as a canvas plus a text layer (select, copy, the browser's find on
 *   drawn pages). Pages far off screen are freed.
 * - Opens fitting one whole page in the view. Zoom: the − / + buttons and the box, Fit
 *   page / Fit width, Ctrl/⌘ + wheel or a trackpad pinch (zooms about the pointer),
 *   Ctrl/⌘ + = / − / 0 while the pointer is over it. The page in view is kept in place.
 *   A zoom stretches what is drawn at once and redraws it sharp when the zooming pauses.
 * - A click on a contents entry (tabs/manual.py) scrolls to its page; the document is
 *   loaded once, the first time the tab is shown.
 */
(function () {
  "use strict";
  var LIB = "/_suite/pdfjs/pdf.min.mjs", WORKER = "/_suite/pdfjs/pdf.worker.min.mjs";
  var MIN = 0.25, MAX = 5, GAP = 12;
  var V = {doc: null, loading: false, pages: [], base: null, scale: 1, fit: "page",
           pending: null, redraw: 0, lib: null};

  function el(id) { return document.getElementById(id); }
  function view() { return el("man-view"); }
  function url() {
    var p = document.querySelector("[data-url]");
    return p ? p.getAttribute("data-url") : "";
  }

  // ---------------------------------------------------------------- loading
  function load() {
    var u = url(), box = view();
    if (V.doc || V.loading || !u || !box) { return; }
    V.loading = true;
    status("Loading the manual…");
    import(LIB).then(function (lib) {
      V.lib = lib;
      lib.GlobalWorkerOptions.workerSrc = WORKER;
      return lib.getDocument({url: u, disableAutoFetch: true, disableStream: false}).promise;
    }).then(function (doc) {
      V.doc = doc;
      return doc.getPage(1);
    }).then(function (p1) {
      V.base = p1.getViewport({scale: 1});
      build();
      fitTo("page");
      status("");
      if (V.pending) { var n = V.pending; V.pending = null; go(n); }
    }).catch(function (e) {
      V.loading = false;
      status("The manual couldn't be opened: " + (e && e.message ? e.message : e));
    });
  }

  function status(t) { var s = el("man-status"); if (s) { s.textContent = t; } }

  function build() {
    var box = view();
    box.innerHTML = "";
    V.pages = [];
    var io = new IntersectionObserver(seen, {root: box, rootMargin: "100% 0px"});
    for (var i = 1; i <= V.doc.numPages; i++) {
      var d = document.createElement("div");
      d.className = "man-page";
      d.dataset.page = i;
      box.appendChild(d);
      V.pages.push({div: d, drawn: 0, task: null, visible: false});
      io.observe(d);
    }
    size();
    var total = el("man-total");
    if (total) { total.textContent = "/ " + V.doc.numPages; }
    box.addEventListener("scroll", onScroll, {passive: true});
  }

  // ---------------------------------------------------------------- drawing
  function size() {
    var w = V.base.width * V.scale, h = V.base.height * V.scale;
    V.pages.forEach(function (p) {
      p.div.style.width = w + "px";
      p.div.style.height = h + "px";
      p.div.style.setProperty("--scale-factor", V.scale);
    });
    var z = el("man-zoom");
    if (z && document.activeElement !== z) { z.value = Math.round(V.scale * 100) + " %"; }
  }

  function seen(entries) {
    entries.forEach(function (e) {
      var p = V.pages[+e.target.dataset.page - 1];
      p.visible = e.isIntersecting;
      if (p.visible) { draw(p); }
    });
    prune();
  }

  function draw(p) {
    if (!V.doc || p.drawn === V.scale || p.task) { return; }
    var n = +p.div.dataset.page, scale = V.scale;
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    p.task = V.doc.getPage(n).then(function (page) {
      var vp = page.getViewport({scale: scale});
      var c = document.createElement("canvas");
      c.width = Math.floor(vp.width * dpr);
      c.height = Math.floor(vp.height * dpr);
      c.style.width = "100%"; c.style.height = "100%";
      var r = page.render({canvasContext: c.getContext("2d"), viewport: vp,
                           transform: dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : null});
      return r.promise.then(function () {
        var tl = document.createElement("div");
        tl.className = "textLayer";
        var old = p.div.querySelectorAll("canvas, .textLayer, .linkLayer");
        p.div.appendChild(c);
        p.div.appendChild(tl);
        old.forEach(function (o) { o.remove(); });
        p.drawn = scale;
        return page.getTextContent().then(function (tc) {
          return new V.lib.TextLayer({textContentSource: tc, container: tl,
                                      viewport: vp}).render();
        }).then(function () { return links(p, page, vp); });
      });
    }).catch(function () { /* a cancelled or failed page: left as it was */ })
      .then(function () {
        p.task = null;
        if (p.visible && p.drawn !== V.scale) { draw(p); }   // zoomed meanwhile
      });
  }

  // ---------------------------------------------------------------- links
  // The page's link annotations as boxes over it (in % of the page, so they follow a
  // zoom): a section, figure or citation link goes to its place, a web link opens.
  function links(p, page, vp) {
    return page.getAnnotations({intent: "display"}).then(function (anns) {
      var layer = document.createElement("div");
      layer.className = "linkLayer";
      anns.forEach(function (a) {
        if (a.subtype !== "Link" || !(a.dest || a.url)) { return; }
        var r = vp.convertToViewportRectangle(a.rect);
        var x0 = Math.min(r[0], r[2]), x1 = Math.max(r[0], r[2]);
        var y0 = Math.min(r[1], r[3]), y1 = Math.max(r[1], r[3]);
        var l = document.createElement("a");
        l.style.left = (100 * x0 / vp.width) + "%";
        l.style.top = (100 * y0 / vp.height) + "%";
        l.style.width = (100 * (x1 - x0) / vp.width) + "%";
        l.style.height = (100 * (y1 - y0) / vp.height) + "%";
        if (a.url) {
          l.href = a.url; l.target = "_blank"; l.rel = "noopener"; l.title = a.url;
        } else {
          l.href = "#";
          l.addEventListener("click", function (ev) {
            ev.preventDefault(); ev.stopPropagation();
            toDest(a.dest);
          });
        }
        layer.appendChild(l);
      });
      p.div.querySelectorAll(".linkLayer").forEach(function (o) { o.remove(); });
      p.div.appendChild(layer);
    });
  }

  function toDest(dest) {
    var d = typeof dest === "string" ? V.doc.getDestination(dest) : Promise.resolve(dest);
    d.then(function (arr) {
      if (!arr) { return null; }
      var ref = arr[0];
      var idx = typeof ref === "number" ? Promise.resolve(ref) : V.doc.getPageIndex(ref);
      return idx.then(function (i) {
        var top = (arr[1] && arr[1].name === "XYZ" && arr[3] != null) ? arr[3] : null;
        var box = view(), div = V.pages[i].div;
        var y = div.offsetTop - GAP;
        if (top !== null) {             // PDF y runs up from the bottom of the page
          y = div.offsetTop + (V.base.height - top) * V.scale - GAP;
        }
        box.scrollTop = Math.max(0, y);
      });
    }).catch(function () { /* a broken link: nothing */ });
  }

  function prune() {
    // keep the drawn pages near the view; free the rest (canvases are big)
    var near = V.pages.map(function (p, i) { return p.visible ? i : -1; })
                      .filter(function (i) { return i >= 0; });
    if (!near.length) { return; }
    var lo = Math.min.apply(null, near) - 3, hi = Math.max.apply(null, near) + 3;
    V.pages.forEach(function (p, i) {
      if ((i < lo || i > hi) && p.drawn && !p.task) {
        p.div.querySelectorAll("canvas, .textLayer, .linkLayer").forEach(function (o) { o.remove(); });
        p.drawn = 0;
      }
    });
  }

  // ---------------------------------------------------------------- zoom
  function anchor(cx, cy) {
    // what lies under the point (cx, cy) of the view, as page + fraction
    var box = view(), y = box.scrollTop + cy, x = box.scrollLeft + cx;
    var ph = V.base.height * V.scale + GAP;
    var i = Math.max(0, Math.min(V.pages.length - 1, Math.floor(y / ph)));
    var d = V.pages[i].div;
    return {i: i, fy: (y - d.offsetTop) / d.offsetHeight,
            fx: (x - d.offsetLeft) / Math.max(1, d.offsetWidth), cx: cx, cy: cy};
  }

  function restore(a) {
    var box = view(), d = V.pages[a.i].div;
    box.scrollTop = d.offsetTop + a.fy * d.offsetHeight - a.cy;
    box.scrollLeft = d.offsetLeft + a.fx * d.offsetWidth - a.cx;
  }

  function zoom(s, cx, cy, fit) {
    if (!V.doc) { return; }
    var box = view();
    s = Math.max(MIN, Math.min(MAX, s));
    if (Math.abs(s - V.scale) < 1e-4) { return; }
    var a = anchor(cx === undefined ? box.clientWidth / 2 : cx,
                   cy === undefined ? 0 : cy);
    V.scale = s;
    V.fit = fit || null;
    size();
    restore(a);
    clearTimeout(V.redraw);           // the stretched canvases show at once; sharp later
    V.redraw = setTimeout(function () {
      V.pages.forEach(function (p) { if (p.visible) { draw(p); } });
      prune();
    }, 180);
  }

  function fitTo(kind) {
    var box = view();
    if (!V.base || !box.clientWidth) { return; }
    var sw = (box.clientWidth - 2 * GAP) / V.base.width;
    var sh = (box.clientHeight - 2 * GAP) / V.base.height;
    zoom(kind === "width" ? sw : Math.min(sw, sh), undefined, undefined, kind);
    if (kind === "page") {
      var a = anchor(0, box.clientHeight / 2);
      box.scrollTop = V.pages[a.i].div.offsetTop - GAP;
    }
  }

  // ---------------------------------------------------------------- navigation
  function go(n) {
    if (!V.doc) { V.pending = n; load(); return; }
    n = Math.max(1, Math.min(V.doc.numPages, n | 0));
    view().scrollTop = V.pages[n - 1].div.offsetTop - GAP;
  }

  function onScroll() {
    var box = view();
    if (!V.base) { return; }
    var ph = V.base.height * V.scale + GAP;
    var n = Math.floor((box.scrollTop + box.clientHeight / 3) / ph) + 1;
    var f = el("man-page");
    if (f && document.activeElement !== f) { f.value = Math.min(n, V.pages.length); }
  }

  // ---------------------------------------------------------------- events
  document.addEventListener("click", function (ev) {
    var a = ev.target.closest && ev.target.closest(".man-link[data-page]");
    if (a) { ev.preventDefault(); go(+a.getAttribute("data-page")); return; }
    var b = ev.target.closest && ev.target.closest("[data-man]");
    if (!b || !V.doc) { return; }
    var what = b.getAttribute("data-man");
    if (what === "in") { zoom(V.scale * 1.25); }
    else if (what === "out") { zoom(V.scale / 1.25); }
    else if (what === "page" || what === "width") { fitTo(what); }
  });

  document.addEventListener("change", function (ev) {
    if (ev.target.id === "man-page") { go(parseInt(ev.target.value, 10)); }
    if (ev.target.id === "man-zoom") {
      var v = parseFloat(ev.target.value);
      if (v > 0) { zoom(v / 100); }
      ev.target.value = Math.round(V.scale * 100) + " %";
    }
  });
  document.addEventListener("keydown", function (ev) {
    if ((ev.target.id === "man-page" || ev.target.id === "man-zoom") && ev.key === "Enter") {
      ev.target.blur();
    }
  });

  // pinch (Chromium, Firefox and newer WebKit send it as Ctrl + wheel) and Ctrl/⌘ + wheel
  document.addEventListener("wheel", function (ev) {
    var box = view();
    if (!box || !V.doc || !(ev.ctrlKey || ev.metaKey) || !box.contains(ev.target)) { return; }
    ev.preventDefault();
    var r = box.getBoundingClientRect();
    var k = Math.exp(-ev.deltaY * (ev.deltaMode === 1 ? 0.05 : 0.0025));
    zoom(V.scale * k, ev.clientX - r.left, ev.clientY - r.top);
  }, {passive: false});

  // older WebKit (Safari, the macOS app's web view): gesture events for a pinch
  var g0 = null;
  document.addEventListener("gesturestart", function (ev) {
    var box = view();
    if (!box || !V.doc || !box.contains(ev.target)) { return; }
    ev.preventDefault();
    g0 = V.scale;
  }, {passive: false});
  document.addEventListener("gesturechange", function (ev) {
    if (g0 === null) { return; }
    ev.preventDefault();
    var r = view().getBoundingClientRect();
    zoom(g0 * ev.scale, ev.clientX - r.left, ev.clientY - r.top);
  }, {passive: false});
  document.addEventListener("gestureend", function () { g0 = null; });

  var hover = false;
  document.addEventListener("pointerover", function (ev) {
    var box = view();
    hover = !!(box && box.contains(ev.target));
  });
  document.addEventListener("keydown", function (ev) {
    if (!hover || !V.doc || !(ev.ctrlKey || ev.metaKey)) { return; }
    if (ev.key === "=" || ev.key === "+") { ev.preventDefault(); zoom(V.scale * 1.25); }
    else if (ev.key === "-") { ev.preventDefault(); zoom(V.scale / 1.25); }
    else if (ev.key === "0") { ev.preventDefault(); fitTo("page"); }
  });

  // load when the tab is first shown; keep a fit when the pane changes size (not while a
  // handle is being dragged: once, on release)
  var lastW = 0, lastH = 0, rz = 0;
  setInterval(function () {
    var box = view();
    if (!box || !box.offsetParent) { return; }
    if (!V.doc) { load(); return; }
    if (document.body.classList.contains("resizing")) { return; }
    if (box.clientWidth !== lastW || box.clientHeight !== lastH) {
      lastW = box.clientWidth; lastH = box.clientHeight;
      if (V.fit) { clearTimeout(rz); rz = setTimeout(function () { fitTo(V.fit); }, 120); }
    }
  }, 400);

  window.manualViewer = {go: go, zoom: function (s) { zoom(s); }, fit: fitTo,
                         state: function () {
                           return {loaded: !!V.doc, scale: V.scale, fit: V.fit,
                                   pages: V.doc ? V.doc.numPages : 0,
                                   drawn: V.pages.filter(function (p) { return p.drawn; })
                                                 .map(function (p) { return +p.div.dataset.page; }),
                                   top: view() ? view().scrollTop : 0};
                         }};
})();
