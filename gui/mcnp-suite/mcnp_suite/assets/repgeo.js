/* Repeated structures: picking a lattice's elements to fill.
 *
 * Board elements carry data-rg-pos ("i,j"); the board (data-rg-u, data-rg-edit) the lattice
 * it shows. Click an element to pick it (alone); Shift / Ctrl / Cmd-click adds it or takes
 * it away; drag a box over the board to pick every element it touches (with Shift / Ctrl /
 * Cmd: added to the pick). Escape clears. The pick goes to Dash as the rg-picked store
 * (["i,j", ...]); it is kept while the same lattice is on the board (the board is redrawn
 * after every fill) and dropped when another is shown.
 */
(function () {
  let picked = new Set();
  let shownU = null;
  let drag = null;               // {x, y, add, base: Set, box: element, moved}

  function grid() { return document.querySelector("#rg-board [data-rg-u]"); }
  function editable() { const g = grid(); return g && g.dataset.rgEdit === "1"; }
  function elements() {
    const g = grid();
    return g ? Array.prototype.slice.call(g.querySelectorAll("[data-rg-pos]")) : [];
  }
  function paint() {
    elements().forEach(el => el.classList.toggle("rg-picked", picked.has(el.dataset.rgPos)));
  }
  function send() {
    const dc = window.dash_clientside;
    if (dc && dc.set_props) dc.set_props("rg-picked", {data: Array.from(picked)});
  }

  // the board redrawn (a fill, another lattice, the store cleared by "Clear pick")
  function sync() {
    const g = grid();
    if (!g) return;                          // (mid-redraw, or a pin shown: keep the pick)
    const u = g.dataset.rgU;
    if (u !== shownU) {
      shownU = u;
      if (picked.size) { picked = new Set(); send(); }
    }
    paint();
  }
  const watch = new MutationObserver(function (muts) {
    for (const m of muts) {
      const t = m.target;
      if (t && t.closest && t.closest("#rg-board")) { sync(); return; }
      if (t && t.id === "rg-board") { sync(); return; }
    }
  });
  function attach() {
    const b = document.getElementById("rg-board");
    if (!b) { setTimeout(attach, 500); return; }
    watch.observe(b, {childList: true, subtree: true});
    sync();
  }
  attach();

  document.addEventListener("click", function (e) {      // "Clear pick"
    if (e.target && e.target.closest && e.target.closest("#rg-unpick")) {
      picked = new Set(); paint(); send();
    }
  });

  function hits(r) {
    return elements().filter(el => {
      const b = el.getBoundingClientRect();
      return b.right >= r.left && b.left <= r.right && b.bottom >= r.top && b.top <= r.bottom;
    }).map(el => el.dataset.rgPos);
  }

  document.addEventListener("pointerdown", function (e) {
    if (e.button !== 0 || !editable()) return;
    const g = grid();
    if (!g || !g.contains(e.target)) return;
    drag = {x: e.clientX, y: e.clientY, add: e.shiftKey || e.ctrlKey || e.metaKey,
            base: new Set(picked), box: null, moved: false,
            el: e.target.closest("[data-rg-pos]")};
    e.preventDefault();
  });

  document.addEventListener("pointermove", function (e) {
    if (!drag) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (!drag.moved && Math.abs(dx) + Math.abs(dy) < 5) return;
    drag.moved = true;
    if (!drag.box) {
      drag.box = document.createElement("div");
      drag.box.className = "rg-lasso";
      document.body.appendChild(drag.box);
    }
    const r = {left: Math.min(drag.x, e.clientX), top: Math.min(drag.y, e.clientY),
               right: Math.max(drag.x, e.clientX), bottom: Math.max(drag.y, e.clientY)};
    Object.assign(drag.box.style, {left: r.left + "px", top: r.top + "px",
                                   width: (r.right - r.left) + "px",
                                   height: (r.bottom - r.top) + "px"});
    picked = new Set(drag.add ? drag.base : []);
    hits(r).forEach(p => picked.add(p));
    paint();
  });

  document.addEventListener("pointerup", function () {
    if (!drag) return;
    if (drag.box) drag.box.remove();
    if (!drag.moved) {                       // a click
      const p = drag.el ? drag.el.dataset.rgPos : null;
      if (drag.add) {
        if (p) { if (picked.has(p)) picked.delete(p); else picked.add(p); }
      } else {
        picked = new Set(p && !(picked.size === 1 && picked.has(p)) ? [p] : []);
      }
      paint();
    }
    drag = null;
    send();
  });

  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && picked.size && grid()) {
      picked = new Set(); paint(); send();
    }
  });
})();
