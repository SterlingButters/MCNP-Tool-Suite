/* Every control explains itself: the suite's tooltip texts (ui/help.py, served as
   /_suite/help.json) are put on the controls as their title — by element id, or for
   pattern-matching ids ({"type": …, …}) by "type:value" then "type". Dash's Input,
   Dropdown, RadioItems … take no title of their own, and callbacks draw new controls
   at any time, so this runs again whenever the page changes. A title the code already
   gave a control is kept. assets/tooltips.js then shows them. */
(function () {
  let TIPS = null;
  function keys(id) {
    if (id.charAt(0) !== "{") return [id];
    let o; try { o = JSON.parse(id); } catch (e) { return [id]; }
    const t = String(o.type || "");
    const other = Object.keys(o).filter(function (k) { return k !== "type"; }).sort()
      .map(function (k) { return String(o[k]); });
    return (other.length ? [t + ":" + other[0]] : []).concat([t]);
  }
  function tipFor(id) {
    const ks = keys(id);
    for (let i = 0; i < ks.length; i++) if (TIPS[ks[i]]) return TIPS[ks[i]];
    return null;
  }
  function apply() {
    if (!TIPS) return;
    document.querySelectorAll("[id]").forEach(function (el) {
      if (el.hasAttribute("title") || el.dataset.tipHeld !== undefined) return;
      const t = tipFor(el.id);
      if (t) el.setAttribute("title", t);
    });
  }
  let pending = false;
  function soon() {
    if (pending) return;
    pending = true;
    requestAnimationFrame(function () { pending = false; apply(); });
  }
  fetch("/_suite/help.json").then(function (r) { return r.json(); }).then(function (t) {
    TIPS = t; apply();
    new MutationObserver(soon).observe(document.documentElement, {childList: true, subtree: true});
  }).catch(function () {});
})();
