// One redraw for a burst of store updates.
//
// Every change to Dash's store (a callback asked for, sent, answered; a prop set; a loading
// state) tells every component on the page to check whether it changed: ~2,600 components,
// about 5 ms a time, and one edit of the deck makes some 300 such changes (some 1.5 s of
// the browser's time, the same for a small deck as a big one). The renderer's own
// bookkeeping still sees each change at once; the components are told once the burst is
// over (the next task), so they redraw once. A user's own input (a key, a click) still
// reaches them at once, so what is typed shows as it is typed.
//
// The renderer keeps its store at window.store; it is caught as it is set, before the
// components subscribe to it.
(function () {
  var held;
  try {
    Object.defineProperty(window, "store", {
      configurable: true,
      get: function () { return held; },
      set: function (s) {
        held = s;
        if (!s || s.__suiteBatched || typeof s.subscribe !== "function") return;
        s.__suiteBatched = true;
        var subscribe = s.subscribe;
        s.subscribe = function (listener) {
          var due = false;
          var run = function () { if (due) { due = false; listener(); } };
          return subscribe.call(this, function () {
            var e = window.event;
            if (e && e.type !== "message") { due = false; listener(); return; }
            if (!due) { due = true; later(run); }
          });
        };
      }
    });
  } catch (err) { /* (left as it was: a redraw per change) */ }

  var queue = [], channel = new MessageChannel();
  channel.port1.onmessage = function () {
    var fs = queue; queue = [];
    for (var i = 0; i < fs.length; i++) fs[i]();
  };
  function later(f) {
    queue.push(f);
    if (queue.length === 1) channel.port2.postMessage(0);
  }
})();
