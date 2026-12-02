/* In the desktop window (desktop.py), tell the launcher two things through pywebview's
 * bridge; in a browser there is no bridge and this does nothing.
 *  - ready(): the page is drawn: the editor is up and Dash's first callbacks have
 *    settled (its title no longer reads "Updating..."), so the window can show.
 *  - unsaved(flag): the deck has unsaved changes (the ● after its name), so closing the
 *    window asks first.
 * The window is hidden until ready, and a hidden page's timers may not run, so this
 * watches the page's changes (MutationObserver) rather than polling.
 */
(function () {
  function start() {
    var api = window.pywebview && window.pywebview.api;
    if (!api || start.done) { return; }
    start.done = true;
    var editor = function () { return document.querySelector(".cm-content"); };
    var updating = function () { return document.title.indexOf("Updating") >= 0; };
    var busy = !!editor() || updating(), unsaved = null;

    function watchUnsaved() {
      var label = document.getElementById("filename-label");
      if (!label) { return false; }
      var report = function () {
        var now = label.textContent.indexOf("●") >= 0;
        if (now !== unsaved) { unsaved = now; api.unsaved(now); }
      };
      new MutationObserver(report).observe(label, {subtree: true, childList: true,
                                                    characterData: true});
      report();
      return true;
    }
    var page = new MutationObserver(function () {
      if (updating()) { busy = true; }
      if (busy && !updating() && editor()) {
        page.disconnect();
        api.ready();
        watchUnsaved();
      }
    });
    page.observe(document.documentElement, {subtree: true, childList: true,
                                            characterData: true});
    if (busy && !updating() && editor()) { page.disconnect(); api.ready(); watchUnsaved(); }
  }
  if (window.pywebview && window.pywebview.api) { start(); }
  window.addEventListener("pywebviewready", start);
})();
