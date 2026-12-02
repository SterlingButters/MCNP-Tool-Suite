/* The equation editor (MathQuill) sizes brackets, roots and fractions when it mounts. An
   editor mounted in a hidden panel measures zero and draws them flat, so each editor is
   watched and reflowed the moment it is shown. */
(function () {
    if (typeof ResizeObserver === "undefined") { return; }
    var seen = new WeakMap();
    var ro = new ResizeObserver(function (entries) {
        entries.forEach(function (e) {
            var el = e.target, was = seen.get(el) || 0, w = e.contentRect.width;
            seen.set(el, w);
            if (w > 0 && was === 0 && window.MathQuill) {
                try {
                    var api = window.MathQuill.getInterface(2)(el);
                    if (api && api.reflow) { api.reflow(); }
                } catch (err) { /* not (yet) a MathQuill field */ }
            }
        });
    });
    function watch(root) {
        (root.querySelectorAll ? root.querySelectorAll(".mq-editable-field") : []).forEach(
            function (el) { if (!seen.has(el)) { seen.set(el, 0); ro.observe(el); } });
    }
    new MutationObserver(function (muts) {
        muts.forEach(function (m) { m.addedNodes.forEach(function (n) {
            if (n.nodeType !== 1) { return; }
            if (n.classList && n.classList.contains("mq-editable-field") && !seen.has(n)) {
                seen.set(n, 0); ro.observe(n);
            }
            watch(n);
        }); });
    }).observe(document.documentElement, {childList: true, subtree: true});
    document.addEventListener("DOMContentLoaded", function () { watch(document); });
})();
