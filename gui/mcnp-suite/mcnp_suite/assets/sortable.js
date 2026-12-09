/* A list put in order by dragging: a container .sort-list[data-store="<id>"] of items
   .sort-item[data-key]; the ticked ones (.on) come first, in order, and are dragged
   (anywhere on the row but the tick box); the tick box (.sort-inc) adds an item at the
   end or takes it out. Either way the store <id> gets the ticked keys in order
   (dash_clientside.set_props) and Dash draws the list again.

   While dragging, the items move by transforms only (the DOM order stays React's); after a
   drop they stay where they were dropped until Dash's new list arrives (or 1.5 s). The
   keyboard: Space / Enter on a tick box ticks it, Alt+↑ / Alt+↓ move its item. */
(function () {
  "use strict";
  var drag = null;

  function each(list, f) { Array.prototype.forEach.call(list.children, f); }
  function ticked(list) {
    return Array.prototype.filter.call(list.children, function (el) {
      return el.classList.contains("sort-item") && el.classList.contains("on");
    });
  }
  function keys(els) { return els.map(function (el) { return el.getAttribute("data-key"); }); }
  function send(list, ks) {
    var dc = window.dash_clientside;
    if (dc && dc.set_props) dc.set_props(list.getAttribute("data-store"), {data: ks});
  }

  /* the transforms go when Dash draws the list again */
  function settle(list) {
    var done = false, obs;
    function clear() {
      if (done) return;
      done = true;
      if (obs) obs.disconnect();
      each(list, function (el) { el.style.transform = ""; el.classList.remove("dragging"); });
      list.classList.remove("sorting");
    }
    obs = new MutationObserver(clear);
    obs.observe(list, {childList: true, subtree: true, characterData: true,
                       attributes: true, attributeFilter: ["data-key"]});
    setTimeout(clear, 1500);
  }

  function down(e) {
    if (e.button !== 0) return;
    var item = e.target.closest && e.target.closest(".sort-list > .sort-item.on");
    if (!item || e.target.closest(".sort-inc")) return;
    var list = item.parentNode, items = ticked(list);
    drag = {list: list, item: item, items: items, from: items.indexOf(item), to: -1,
            y0: e.clientY, moved: false,
            rects: items.map(function (el) { return el.getBoundingClientRect(); })};
    document.addEventListener("pointermove", move, true);
    document.addEventListener("pointerup", up, true);
    document.addEventListener("pointercancel", up, true);
  }

  function move(e) {
    var d = drag;
    if (!d) return;
    var dy = e.clientY - d.y0;
    if (!d.moved) {
      if (Math.abs(dy) < 4) return;
      d.moved = true;
      d.item.classList.add("dragging");
      d.list.classList.add("sorting");
    }
    e.preventDefault();
    var r = d.rects[d.from], first = d.rects[0], last = d.rects[d.rects.length - 1];
    dy = Math.max(first.top - r.top, Math.min(last.bottom - r.bottom, dy));
    d.item.style.transform = "translateY(" + dy + "px)";
    var mid = (r.top + r.bottom) / 2 + dy, to = 0;
    d.rects.forEach(function (q, i) {
      if (i !== d.from && mid > (q.top + q.bottom) / 2) to++;
    });
    d.to = to;
    var gap = d.rects.length > 1 ? d.rects[1].top - d.rects[0].bottom : 0;
    var step = r.bottom - r.top + gap;
    d.items.forEach(function (el, i) {
      if (i === d.from) return;
      var s = (d.from < to && i > d.from && i <= to) ? -step
            : (d.from > to && i >= to && i < d.from) ? step : 0;
      el.style.transform = s ? "translateY(" + s + "px)" : "";
    });
  }

  function up() {
    var d = drag;
    drag = null;
    document.removeEventListener("pointermove", move, true);
    document.removeEventListener("pointerup", up, true);
    document.removeEventListener("pointercancel", up, true);
    if (!d || !d.moved) return;
    if (d.to < 0 || d.to === d.from) {
      each(d.list, function (el) { el.style.transform = ""; el.classList.remove("dragging"); });
      d.list.classList.remove("sorting");
      return;
    }
    var ks = keys(d.items), k = ks.splice(d.from, 1)[0];
    ks.splice(d.to, 0, k);
    var a = d.rects[d.from], b = d.rects[d.to];
    d.item.style.transform = "translateY(" + (d.to > d.from ? b.bottom - a.bottom : b.top - a.top) + "px)";
    settle(d.list);
    send(d.list, ks);
  }

  function tick(item) {
    var list = item.parentNode, ks = keys(ticked(list)), k = item.getAttribute("data-key");
    var i = ks.indexOf(k);
    if (i >= 0) ks.splice(i, 1); else ks.push(k);
    item.classList.toggle("on", i < 0);
    send(list, ks);
  }

  function nudge(item, by) {
    var list = item.parentNode, ks = keys(ticked(list)), k = item.getAttribute("data-key");
    var i = ks.indexOf(k), j = i + by;
    if (i < 0 || j < 0 || j >= ks.length) return;
    ks.splice(i, 1);
    ks.splice(j, 0, k);
    send(list, ks);
  }

  document.addEventListener("pointerdown", down, true);
  document.addEventListener("click", function (e) {
    var box = e.target.closest && e.target.closest(".sort-list > .sort-item > .sort-inc");
    if (box) tick(box.parentNode);
  }, true);
  document.addEventListener("keydown", function (e) {
    var box = e.target.closest && e.target.closest(".sort-list > .sort-item > .sort-inc");
    if (!box) return;
    if ((e.key === " " || e.key === "Enter") && !e.altKey) {
      e.preventDefault();
      tick(box.parentNode);
    } else if (e.altKey && (e.key === "ArrowUp" || e.key === "ArrowDown")) {
      e.preventDefault();
      nudge(box.parentNode, e.key === "ArrowUp" ? -1 : 1);
    }
  }, true);
})();
