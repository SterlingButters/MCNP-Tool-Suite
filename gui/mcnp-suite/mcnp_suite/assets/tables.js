/* DataTables, everywhere in the suite:
 *
 * 1. Sticky headers. Each table scrolls inside its own box (style_table maxHeight); its
 *    header rows (names, then filters) stay on top: every header cell gets `top` = the
 *    height of the header rows above it.
 * 2. Resizable columns. Drag the right edge of a column's header (the cursor changes
 *    there); double-click the edge to reset. Widths are kept per table and column in
 *    this browser (localStorage) and applied with one <style> rule per table, so they
 *    survive DataTable re-renders. Nothing is inserted into the table's own DOM.
 * 3. Dropdown cells. react-select's menu is positioned in the cell, so a table that
 *    scrolls (or a panel edge) would clip it, and it is only as wide as the column.
 *    Open menus are pinned to the window instead (position: fixed under the cell, or
 *    above it when there is more room there), at least 340 px wide and up to 420 px
 *    tall.
 * 4. Header hints (tooltip_header) are shifted to stay inside the panel (clampTips).
 * 5. Shift-click ranges. In a table whose rows have tick boxes (row_selectable "multi"),
 *    Shift-clicking a box sets every row from the last box clicked to this one, in the
 *    order shown (filters and sorting included), to what this box is turning into.
 * 6. Menu filters. A table <id> with a dcc.Store <id>-ddf holding {column: {options:
 *    [{label, value}], multi}} gets a menu in those columns' filter cells instead of the
 *    typed filter. Picking writes the column's clause of filter_query ({col} contains
 *    "a, b"), which the table applies (native filtering) or its callback does (custom).
 */
(function () {
  var EDGE = 6, MIN_W = 36, KEY = "mcnp-suite.col.";
  var styles = {};                       // table id -> <style>

  function tableOf(el) { return el && el.closest ? el.closest(".dash-table-container") : null; }

  // ------------------------------------------------------------------ widths
  function sheet(id) {
    if (!styles[id]) {
      var s = document.createElement("style");
      s.dataset.table = id;
      document.head.appendChild(s);
      styles[id] = s;
    }
    return styles[id];
  }
  function widths(id) {
    var out = {};
    try {
      for (var i = 0; i < localStorage.length; i++) {
        var k = localStorage.key(i);
        if (k.indexOf(KEY + id + "|") === 0) { out[k.slice(KEY.length + id.length + 1)] = +localStorage.getItem(k); }
      }
    } catch (e) { /* storage off */ }
    return out;
  }
  function render(id, w) {
    var sel = "#" + CSS.escape(id), rules = [];
    Object.keys(w).forEach(function (col) {
      if (!(w[col] > 0)) { return; }
      var c = CSS.escape(col), px = Math.round(w[col]) + "px";
      rules.push(sel + " th[data-dash-column=\"" + c + "\"], " + sel + " td[data-dash-column=\"" + c +
                 "\"] { width: " + px + " !important; min-width: " + px + " !important; max-width: " +
                 px + " !important; }");
    });
    sheet(id).textContent = rules.join("\n");
  }
  function save(id, col, px) {
    try {
      if (px) { localStorage.setItem(KEY + id + "|" + col, String(Math.round(px))); }
      else { localStorage.removeItem(KEY + id + "|" + col); }
    } catch (e) { /* storage off */ }
  }

  function edgeOf(ev) {
    var th = ev.target && ev.target.closest ? ev.target.closest("th[data-dash-column]") : null;
    if (!th || !tableOf(th) || !tableOf(th).id) { return null; }
    var r = th.getBoundingClientRect();
    return (r.right - ev.clientX <= EDGE && ev.clientX <= r.right + 1) ? th : null;
  }

  var drag = null, dragged = 0;
  document.addEventListener("pointermove", function (ev) {
    if (drag) {
      var w = Math.max(MIN_W, drag.w0 + ev.clientX - drag.x0);
      drag.w[drag.col] = w;
      render(drag.id, drag.w);
      return;
    }
    document.body.classList.toggle("col-edge", !!edgeOf(ev));
  }, true);
  document.addEventListener("pointerdown", function (ev) {
    var th = edgeOf(ev);
    if (!th || ev.button !== 0) { return; }
    var id = tableOf(th).id, col = th.getAttribute("data-dash-column");
    drag = {id: id, col: col, x0: ev.clientX, w0: th.getBoundingClientRect().width, w: widths(id)};
    document.body.classList.add("col-dragging");
    ev.preventDefault();
    ev.stopPropagation();
  }, true);
  function end(ev) {
    if (!drag) { return; }
    save(drag.id, drag.col, drag.w[drag.col]);
    drag = null;
    dragged = Date.now();
    document.body.classList.remove("col-dragging");
    if (ev) { ev.stopPropagation(); }
    refreshHeads();
  }
  document.addEventListener("pointerup", end, true);
  document.addEventListener("pointercancel", end, true);
  // a drag ends with a click on the header: don't let it sort the column
  document.addEventListener("click", function (ev) {
    if (edgeOf(ev) || Date.now() - dragged < 400) {
      ev.stopPropagation(); ev.preventDefault();
    }
  }, true);
  document.addEventListener("dblclick", function (ev) {
    var th = edgeOf(ev);
    if (!th) { return; }
    var id = tableOf(th).id, w = widths(id), col = th.getAttribute("data-dash-column");
    delete w[col];
    save(id, col, 0);
    render(id, w);
    ev.stopPropagation();
  }, true);

  // ------------------------------------------------------------------ sticky headers
  function stickHeads(container) {
    var inner = container.querySelector(".dash-spreadsheet-inner table");
    if (!inner) { return; }
    var top = 0;
    var rows = inner.querySelectorAll("tr");
    for (var i = 0; i < rows.length; i++) {
      var ths = rows[i].querySelectorAll(":scope > th");
      if (!ths.length) { break; }
      for (var j = 0; j < ths.length; j++) {
        ths[j].classList.add("sticky-head");
        if (ths[j].style.top !== top + "px") { ths[j].style.top = top + "px"; }
      }
      top += rows[i].getBoundingClientRect().height;
    }
    // A table drawing only the rows in view makes its body as tall as its rows: the
    // header (in the same table) pushes the last ones past the end of its scroll, and
    // it counts its rows without their lines (1 px each). Taller than its view, the body
    // is padded by the header's height and a row's worth of lines.
    var body = inner.closest(".dash-virtualized .cell-1-1");
    if (body) {
      var view = body.parentElement;
      var pad = parseFloat(body.style.height) > view.clientHeight ? Math.ceil(top) + 24 + "px"
                                                                  : "";
      if (body.style.paddingBottom !== pad) { body.style.paddingBottom = pad; }
    }
  }
  var known = new WeakSet();
  // A table drawing only the rows in view measures its first row once, as soon as it has
  // one: hidden then (its tab closed, its block folded), 0 px, and it never draws a row.
  // A hidden cell of such a table gives the height its style sets instead (22 px in a
  // compact table, else a full row's 30 px).
  (function () {
    var d = Object.getOwnPropertyDescriptor(Element.prototype, "clientHeight");
    if (!d || !d.get) { return; }
    Object.defineProperty(Element.prototype, "clientHeight", {
      configurable: true, enumerable: d.enumerable,
      get: function () {
        var h = d.get.call(this);
        if (h === 0 && (this.tagName === "TD" || this.tagName === "TH") &&
            this.closest(".dash-virtualized")) {
          var css = parseFloat(getComputedStyle(this).height);
          return css > 0 ? css : 30;
        }
        return h;
      }
    });
  })();
  // A table drawing only the rows in view counts them when it scrolls; one whose rows
  // came while it was hidden (0 px tall) drew none: when its view changes size (its tab
  // opens) it is told it scrolled, and draws the rows now in view.
  var sized = new WeakSet();
  var resized = window.ResizeObserver && new ResizeObserver(function (entries) {
    entries.forEach(function (e) {
      if (e.contentRect.height > 0) { e.target.dispatchEvent(new Event("scroll")); }
    });
  });
  function watchSize(c) {
    var view = resized && c.querySelector(".dash-virtualized .dt-table-container__row-1");
    if (view && !sized.has(view)) { sized.add(view); resized.observe(view); }
  }
  function refreshHeads() {
    if (typeof watchTips === "function") { watchTips(); }
    document.querySelectorAll(".dash-table-container").forEach(function (c) {
      stickHeads(c);
      watchSize(c);
      if (c.id && typeof menuFilters === "function") { menuFilters(c); }
      if (c.id && !known.has(c)) {
        known.add(c);
        render(c.id, widths(c.id));
      }
    });
  }

  // ------------------------------------------------------------------ dropdown menus
  var open = new Set();
  // Dash positions the menu itself (inline style, rewritten on every render), so the
  // pinned geometry goes into CSS variables + a data attribute that a stylesheet rule
  // turns into !important declarations (style.css); React leaves both alone.
  function place(menu) {
    var sel = menu.closest(".Select");
    var ctl = sel && sel.querySelector(".Select-control");
    if (!ctl || !document.body.contains(menu)) { open.delete(menu); return; }
    var r = ctl.getBoundingClientRect();
    var w = Math.max(r.width, 340);
    var left = Math.max(8, Math.min(r.left, window.innerWidth - w - 8));
    var below = window.innerHeight - r.bottom - 8, above = r.top - 8;
    var up = below < 220 && above > below;
    var h = Math.max(120, Math.min(420, up ? above : below));
    var st = menu.style;
    st.setProperty("--pin-left", left + "px");
    st.setProperty("--pin-w", w + "px");
    st.setProperty("--pin-h", h + "px");
    st.setProperty("--pin-top", (r.bottom + 2) + "px");
    st.setProperty("--pin-bottom", (window.innerHeight - r.top + 2) + "px");
    menu.setAttribute("data-pin", up ? "up" : "down");
  }
  function findMenus(root) {
    if (!root.querySelectorAll) { return; }
    var list = root.matches && root.matches(".dash-spreadsheet .Select-menu-outer") ? [root] : [];
    root.querySelectorAll(".dash-spreadsheet .Select-menu-outer").forEach(function (m) { list.push(m); });
    list.forEach(function (m) { open.add(m); place(m); });
  }
  function replaceAll() { open.forEach(place); }
  window.addEventListener("scroll", replaceAll, true);
  window.addEventListener("resize", function () { replaceAll(); refreshHeads(); });

  // ------------------------------------------------------------------ tooltips
  // A header's hint is placed by Dash centred under the cell, so near the panel's edge it
  // is cut off: shift it sideways (a CSS variable; Dash owns its left/top) to stay inside.
  function clampTips() {
    document.querySelectorAll(".dash-tooltip").forEach(function (t) {
      if (t.style.visibility === "hidden") { return; }
      var box = (t.closest(".panel") || document.body).getBoundingClientRect();
      var dx0 = parseFloat(t.style.getPropertyValue("--tip-dx")) || 0;
      var r = t.getBoundingClientRect(), left = r.left - dx0, right = r.right - dx0, dx = 0;
      if (left < box.left + 6) { dx = box.left + 6 - left; }
      else if (right > box.right - 6) { dx = box.right - 6 - right; }
      if (dx !== dx0) { t.style.setProperty("--tip-dx", dx + "px"); }
    });
  }
  var tipPending = false, tipsSeen = new WeakSet();
  function soonClamp() {
    if (!tipPending) {
      tipPending = true;
      requestAnimationFrame(function () { tipPending = false; clampTips(); });
    }
  }
  function watchTips() {                // Dash shows / moves a tooltip by its style
    document.querySelectorAll(".dash-tooltip").forEach(function (t) {
      if (tipsSeen.has(t)) { return; }
      tipsSeen.add(t);
      new MutationObserver(soonClamp).observe(t, {attributes: true, attributeFilter: ["style"],
                                                 childList: true, subtree: true});
      soonClamp();
    });
  }
  document.addEventListener("pointermove", soonClamp, true);

  // ------------------------------------------------------------------ shift-click ranges
  var lastTick = {};                     // table id -> original row index last clicked
  function tableState(id) {
    var st = window.store && window.store.getState();
    var path = st && st.paths && st.paths.strs && st.paths.strs[id];
    if (!path) { return null; }
    var node = st.layout;
    for (var i = 0; i < path.length && node; i++) { node = node[path[i]]; }
    return node && node.props;
  }
  function tickedRow(box) {
    // (the tbody's rows that hold a tick box, in the order shown)
    var tr = box.closest("tr"), body = tr && tr.parentNode;
    if (!body) { return -1; }
    var rows = Array.prototype.filter.call(body.children, function (r) {
      return r.querySelector("td.dash-select-cell input[type=checkbox]");
    });
    return rows.indexOf(tr);
  }
  // A table drawing only the rows in view (virtualization) still gives every row's index
  // in derived_viewport_indices: where in them its drawn rows start is found by their text
  // (the whole drawn run must match, so equal rows don't mislead).
  function drawnFrom(box, props, shown) {
    var body = box.closest("tbody");
    var trs = Array.prototype.filter.call(body ? body.children : [], function (r) {
      return r.querySelector("td.dash-select-cell input[type=checkbox]");
    });
    var texts = trs.map(function (tr) {
      var o = {};
      tr.querySelectorAll("td[data-dash-column]").forEach(function (td) {
        o[td.dataset.dashColumn] = td.innerText.trim();
      });
      return o;
    });
    var data = props.data || [];
    function same(r, t) {
      var row = data[r];
      if (!row) { return false; }
      for (var col in t) {
        var v = row[col];
        if (v !== undefined && v !== null && typeof v !== "object" && String(v).trim() !== t[col]) {
          return false;
        }
      }
      return true;
    }
    for (var k = 0; k + texts.length <= shown.length; k++) {
      var ok = true;
      for (var j = 0; j < texts.length && ok; j++) { ok = same(shown[k + j], texts[j]); }
      if (ok) { return k; }
    }
    return NaN;                             // (not found: a plain click)
  }
  document.addEventListener("click", function (ev) {
    var box = ev.target;
    if (!box || box.tagName !== "INPUT" || box.type !== "checkbox" ||
        !box.closest("td.dash-select-cell")) { return; }
    var tab = tableOf(box);
    if (!tab || !tab.id) { return; }
    var id = tab.id, props = tableState(id);
    if (!props || props.row_selectable !== "multi") { return; }
    var shown = props.derived_viewport_indices || [];
    var at = shown[tickedRow(box) + (props.virtualization ? drawnFrom(box, props, shown) : 0)];
    if (at === undefined) { return; }
    var from = lastTick[id];
    lastTick[id] = at;
    if (!ev.shiftKey || from === undefined || from === at) { return; }
    var a = shown.indexOf(from), b = shown.indexOf(at);
    if (a < 0) { return; }                  // the last one is filtered out: a plain click
    ev.preventDefault(); ev.stopPropagation();
    var sel = (props.selected_rows || []).slice();
    var on = sel.indexOf(at) < 0;           // what the clicked box is turning into
    var lo = Math.min(a, b), hi = Math.max(a, b), set = {};
    sel.forEach(function (r) { set[r] = true; });
    for (var k = lo; k <= hi; k++) {
      if (on) { set[shown[k]] = true; } else { delete set[shown[k]]; }
    }
    var rows = Object.keys(set).map(Number).sort(function (x, y) { return x - y; });
    var data = props.data || [];
    var ids = rows.map(function (r) { return data[r] && data[r].id; })
                  .filter(function (v) { return v !== undefined; });
    var out = {selected_rows: rows};
    if (ids.length === rows.length) { out.selected_row_ids = ids; }
    if (window.dash_clientside && window.dash_clientside.set_props) {
      window.dash_clientside.set_props(id, out);
    }
  }, true);

  // ------------------------------------------------------------------ menu filters
  function clauses(q) {
    return (q || "").split(/\s+&&\s+/).filter(function (c) { return c.trim(); });
  }
  function clauseCol(c) { var m = /^\s*\{([^}]+)\}/.exec(c); return m ? m[1] : null; }
  function clauseValue(c) {
    var m = /^\s*\{[^}]+\}\s+\S+\s+([\s\S]*)$/.exec(c);
    if (!m) { return ""; }
    var v = m[1].trim();
    if (v.charAt(0) === '"') { v = v.slice(1, -1).replace(/\\(.)/g, "$1"); }
    return v;
  }
  function picked(id, col) {
    var props = tableState(id) || {};
    var c = clauses(props.filter_query).filter(function (x) { return clauseCol(x) === col; })[0];
    return c ? clauseValue(c).split(",").map(function (v) { return v.trim(); })
                             .filter(function (v) { return v; }) : [];
  }
  function setPicked(id, col, values) {
    var props = tableState(id) || {};
    var keep = clauses(props.filter_query).filter(function (x) { return clauseCol(x) !== col; });
    if (values.length) { keep.push("{" + col + "} contains " + JSON.stringify(values.join(", "))); }
    // (an empty filter_query is not read back by the table, which then keeps the old
    // clause and puts it back with the next typed filter: an empty clause instead)
    else if (!keep.length) { keep.push("{" + col + "} contains \"\""); }
    if (window.dash_clientside && window.dash_clientside.set_props) {
      window.dash_clientside.set_props(id, {filter_query: keep.join(" && ")});
    }
  }
  function menuText(cfg, vals) {
    if (!vals.length) { return "any"; }
    return vals.map(function (v) {
      var o = (cfg.options || []).filter(function (x) { return String(x.value) === v; })[0];
      return o ? o.label : v;
    }).join(", ");
  }
  var menu = null;
  function closeMenu() { if (menu) { menu.remove(); menu = null; } }
  function openMenu(btn, id, col, cfg) {
    closeMenu();
    var vals = picked(id, col);
    menu = document.createElement("div");
    menu.className = "ddf-menu";
    menu.opened = Date.now();
    function item(label, value, on) {
      var it = document.createElement("div");
      it.className = "ddf-item" + (on ? " on" : "");
      if (cfg.multi && value !== null) {
        var box = document.createElement("span");
        box.className = "ddf-box";
        it.appendChild(box);
      }
      it.appendChild(document.createTextNode(label));
      it.addEventListener("click", function (ev) {
        ev.stopPropagation();
        var now = picked(id, col);
        if (value === null) { now = []; }
        else if (!cfg.multi) { now = [String(value)]; }
        else if (now.indexOf(String(value)) >= 0) { now.splice(now.indexOf(String(value)), 1); }
        else { now.push(String(value)); }
        setPicked(id, col, now);
        if (!cfg.multi || value === null) { closeMenu(); }
        else { it.classList.toggle("on"); }
        btn.firstChild.textContent = menuText(cfg, now);
      });
      menu.appendChild(it);
    }
    item("any", null, !vals.length);
    (cfg.options || []).forEach(function (o) {
      item(o.label, o.value, vals.indexOf(String(o.value)) >= 0);
    });
    document.body.appendChild(menu);
    var r = btn.getBoundingClientRect();
    menu.style.minWidth = Math.max(r.width, 160) + "px";
    var below = window.innerHeight - r.bottom;
    if (below < 200 && r.top > below) {
      menu.style.bottom = (window.innerHeight - r.top + 2) + "px";
      menu.style.maxHeight = Math.min(320, r.top - 12) + "px";
    } else {
      menu.style.top = (r.bottom + 2) + "px";
      menu.style.maxHeight = Math.min(320, below - 12) + "px";
    }
    menu.style.left = Math.min(r.left, window.innerWidth - Math.max(r.width, 160) - 8) + "px";
  }
  document.addEventListener("pointerdown", function (ev) {
    if (menu && !menu.contains(ev.target) && !(ev.target.closest && ev.target.closest(".ddf-btn"))) {
      closeMenu();
    }
  }, true);
  document.addEventListener("keydown", function (ev) { if (ev.key === "Escape") { closeMenu(); } });
  window.addEventListener("scroll", function (ev) {
    // (not the scroll that brought the button into view as it was clicked)
    if (menu && !menu.contains(ev.target) && Date.now() - menu.opened > 400) { closeMenu(); }
  }, true);
  function menuFilters(container) {
    var props = tableState(container.id + "-ddf");
    var cfgs = props && props.data;
    if (!cfgs) { return; }
    Object.keys(cfgs).forEach(function (col) {
      var cfg = cfgs[col];
      var th = container.querySelector("th.dash-filter[data-dash-column=\"" + CSS.escape(col) + "\"]");
      if (!th) { return; }
      var btn = th.querySelector(":scope > .ddf-btn");
      if (!btn) {
        th.classList.add("ddf-on");
        if (getComputedStyle(th).position === "static") { th.style.position = "relative"; }
        btn = document.createElement("button");
        btn.type = "button";
        btn.className = "ddf-btn";
        btn.dataset.col = col;
        btn.appendChild(document.createElement("span"));
        btn.addEventListener("click", function (ev) {
          ev.stopPropagation(); ev.preventDefault();
          var c = (tableState(container.id + "-ddf") || {}).data || {};
          if (menu) { closeMenu(); return; }
          openMenu(btn, container.id, col, c[col] || cfg);
        });
        th.appendChild(btn);
      }
      var text = menuText(cfg, picked(container.id, col));
      if (btn.firstChild.textContent !== text) { btn.firstChild.textContent = text; }
      btn.title = "Show only the rows with " + (cfg.multi ? "any of the picked values" : "this value");
    });
  }

  // ------------------------------------------------------------------ watch the page
  var pending = false;
  new MutationObserver(function (records) {
    records.forEach(function (rec) {
      rec.addedNodes.forEach(function (n) { if (n.nodeType === 1) { findMenus(n); } });
    });
    if (!pending) {
      pending = true;
      requestAnimationFrame(function () { pending = false; refreshHeads(); });
    }
  }).observe(document.documentElement, {childList: true, subtree: true});
})();
