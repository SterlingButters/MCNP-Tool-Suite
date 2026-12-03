/* Sections fold: a click on a section's title opens or closes it (<details>), and the
   state is remembered in this browser (localStorage, per tab and section) and put back
   whenever the section is drawn again. */
(function () {
  const KEY = "mcnp-suite.sections";
  function load() { try { return JSON.parse(localStorage.getItem(KEY) || "{}"); } catch (e) { return {}; } }
  function save(s) { try { localStorage.setItem(KEY, JSON.stringify(s)); } catch (e) {} }
  function key(d) {
    const panel = d.closest(".panel");
    const h = d.querySelector(":scope > summary h3");
    return (panel ? panel.id : "") + "/" + (d.id || (h ? h.textContent.trim() : ""));
  }
  function apply(root) {
    const s = load();
    (root.querySelectorAll ? root : document).querySelectorAll("details.section").forEach(function (d) {
      if (d.dataset.secInit) return;
      d.dataset.secInit = "1";
      const k = key(d);
      if (k in s && d.open !== s[k]) d.open = s[k];
    });
  }
  document.addEventListener("toggle", function (e) {
    const d = e.target;
    if (!(d instanceof HTMLDetailsElement) || !d.classList.contains("section")) return;
    if (!d.dataset.secInit) return;
    const s = load(); s[key(d)] = d.open; save(s);
  }, true);
  new MutationObserver(function () { apply(document); })
    .observe(document.documentElement, {childList: true, subtree: true});
  document.addEventListener("DOMContentLoaded", function () { apply(document); });
})();

/* Card blocks (<details class="card-block">) are drawn again whenever their tab's cards
   change: one opened or closed by hand stays so (for this page's life). */
(function () {
  const state = {};
  function key(d) {
    const panel = d.closest(".panel");
    const h = d.querySelector(":scope > summary .card-head");
    return (panel ? panel.id : "") + "/" + (h ? h.textContent.trim() : "");
  }
  function apply() {
    document.querySelectorAll("details.card-block").forEach(function (d) {
      if (d.dataset.cardInit) return;
      d.dataset.cardInit = "1";
      const k = key(d);
      if (k in state && d.open !== state[k]) d.open = state[k];
    });
  }
  document.addEventListener("click", function (e) {
    const s = e.target.closest && e.target.closest("details.card-block > summary");
    if (!s) return;
    const d = s.parentElement;
    setTimeout(function () { state[key(d)] = d.open; }, 0);
  }, true);
  new MutationObserver(apply).observe(document.documentElement, {childList: true, subtree: true});
})();
