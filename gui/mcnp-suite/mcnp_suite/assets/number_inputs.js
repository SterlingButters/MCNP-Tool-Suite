/* Number boxes (dcc.Input type="number", debounce) commit what was typed even when it is
   the number the box last sent before a callback changed it.

   Dash 4.5's Input sends a debounced number on Enter / blur through handlers memoised on
   n_submit / n_blur, which compare the typed number with the `value` prop as it was when
   those last changed: type 2 (sent), let the deck change the box to 7, type 2 again, and
   Dash compares 2 with its stale 2 and sends nothing. After Dash's own handler has run,
   this checks the number in the box against the prop in the store and sends it when they
   differ. (tests/gui/test_deck_sync.py types a number back to prove it.) */
(function () {
  function current(id) {
    const s = window.store && window.store.getState();
    const path = s && s.paths && s.paths.strs && s.paths.strs[id];
    if (!path) return undefined;
    let node = s.layout;
    for (const k of path) node = node[k];
    return node && node.props ? node.props.value : undefined;
  }

  function commit(el) {
    if (!(el instanceof HTMLInputElement) || el.type !== "number" || !el.id) return;
    if (el.id.charAt(0) === "{") return;           // pattern-matching ids: left to Dash
    setTimeout(function () {
      if (!window.dash_clientside || !window.dash_clientside.set_props) return;
      const text = el.value;
      if (text === "" || !el.checkValidity()) return;
      const v = Number(text);
      if (!Number.isFinite(v)) return;
      const was = current(el.id);
      if (was === undefined || was === v) return;
      window.dash_clientside.set_props(el.id, {value: v});
    }, 0);
  }

  document.addEventListener("keydown", function (e) {
    if (e.key === "Enter") commit(e.target);
  }, true);
  document.addEventListener("focusout", function (e) { commit(e.target); }, true);
})();
