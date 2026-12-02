/* Sources › Arbitrary source: a variable chip puts its name into the equation box the user
   was last in on that card (its pdf / limits / equation), at the cursor, through
   MathQuill's API, so the box's own edit handler sends the new value to Dash. */
(function () {
    function field(el) {
        return el && el.closest ? el.closest(".mq-editable-field") : null;
    }
    function api(el) {
        try { return window.MathQuill.getInterface(2)(el); } catch (e) { return null; }
    }
    document.addEventListener("focusin", function (e) {
        var f = field(e.target), card = f && f.closest(".ssv-card");
        if (card && !f.closest(".ssv-name")) { card.__ssvField = f; }
    });
    // keep the cursor where it is: the chip must not take the focus
    document.addEventListener("mousedown", function (e) {
        if (e.target.closest && e.target.closest(".ssv-chip")) { e.preventDefault(); }
    });
    document.addEventListener("click", function (e) {
        var chip = e.target.closest && e.target.closest(".ssv-chip");
        if (!chip || !window.MathQuill) { return; }
        var card = chip.closest(".ssv-card");
        var f = card && card.__ssvField;
        if (!f || !document.body.contains(f) || f.offsetParent === null) {
            // not typed in yet: the visible equation (the dependent one, or the pdf)
            f = Array.prototype.find.call(card.querySelectorAll(".ssv-eq .mq-editable-field"),
                function (x) { return x.offsetParent !== null && !x.closest(".ssv-name") &&
                                      !x.closest(".ssv-lim"); });
        }
        var mq = f && api(f);
        if (!mq) { return; }
        mq.write(chip.getAttribute("data-latex"));
        mq.focus();
    });
})();
