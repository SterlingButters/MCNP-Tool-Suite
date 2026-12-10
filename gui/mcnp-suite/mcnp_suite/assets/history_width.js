/* The history drawing's room: the width of .hist-graph (the plotter's history view, beside
   its card) sent to the store hist-width whenever it changes by more than a few pixels,
   so the server lays the configurations out in lines that fit (tabs/history.py). Hidden
   (width 0): nothing sent. */
(function () {
  "use strict";
  var seen = null, sent = 0, timer = null;

  function send(w) {
    var dc = window.dash_clientside;
    if (!dc || !dc.set_props || !w || Math.abs(w - sent) < 16) return;
    sent = w;
    dc.set_props("hist-width", {data: w});
  }

  function watch() {
    var el = document.querySelector(".hist-graph");
    if (!el || el === seen || !window.ResizeObserver) return;
    seen = el;
    new ResizeObserver(function (entries) {
      var w = Math.round(entries[0].contentRect.width);
      clearTimeout(timer);
      timer = setTimeout(function () { send(w); }, 150);
    }).observe(el);
  }

  setInterval(watch, 1000);
})();
