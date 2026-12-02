/* Tooltips: any element with a title shows it in a themed box shortly after the pointer
   rests on it (line breaks kept, wide enough for a paragraph), instead of the browser's
   small, slow one. The title is lent to the box while the pointer is on the element and
   given back when it leaves. Not inside plots or 3-D views (their own hover labels). */
(function () {
  let box = null, owner = null, timer = null, x = 0, y = 0;
  function ensure() {
    if (!box) { box = document.createElement("div"); box.className = "tipbox"; document.body.appendChild(box); }
    return box;
  }
  function hide() {
    clearTimeout(timer); timer = null;
    if (owner && owner.dataset.tipHeld !== undefined) {
      if (!owner.getAttribute("title")) owner.setAttribute("title", owner.dataset.tipHeld);
      delete owner.dataset.tipHeld;
    }
    owner = null;
    if (box) box.style.display = "none";
  }
  function place() {
    const b = ensure(), w = b.offsetWidth, h = b.offsetHeight;
    let left = x + 14, top = y + 18;
    if (left + w > window.innerWidth - 8) left = Math.max(8, window.innerWidth - w - 8);
    if (top + h > window.innerHeight - 8) top = Math.max(8, y - h - 12);
    b.style.left = left + "px"; b.style.top = top + "px";
  }
  document.addEventListener("mouseover", function (e) {
    const t = e.target.closest && e.target.closest("[title]");
    if (!t || t === owner) return;
    if (t.closest(".js-plotly-plot, .vtk-view, canvas, svg")) return;
    hide();
    const text = t.getAttribute("title");
    if (!text) return;
    owner = t; t.dataset.tipHeld = text; t.removeAttribute("title");
    timer = setTimeout(function () {
      const b = ensure(); b.textContent = text; b.style.display = "block"; place();
    }, 350);
  }, true);
  document.addEventListener("mousemove", function (e) {
    x = e.clientX; y = e.clientY;
    if (owner && !owner.contains(e.target)) hide();
  }, true);
  document.addEventListener("mousedown", hide, true);
  document.addEventListener("scroll", hide, true);
  window.addEventListener("blur", hide);
})();
