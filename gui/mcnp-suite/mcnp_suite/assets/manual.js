/* Manual tab: a click on a contents entry (tabs/manual.py) opens the PDF at its page.
   The address changes on every click (?n=…) so the viewer jumps even to the page it
   shows; the click on a folder's title doesn't fold it (the arrow does). */
(function () {
  var n = 0;
  document.addEventListener("click", function (ev) {
    var a = ev.target.closest && ev.target.closest(".man-link[data-page]");
    if (!a) { return; }
    ev.preventDefault();
    var panel = a.closest("[data-url]"), url = panel && panel.getAttribute("data-url");
    if (!url || !window.dash_clientside || !window.dash_clientside.set_props) { return; }
    n += 1;
    window.dash_clientside.set_props("man-pdf", {src: url + "?n=" + n + "#page=" + a.getAttribute("data-page")});
  });
})();
