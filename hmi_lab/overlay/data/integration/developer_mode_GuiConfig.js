// Simulator-only settings. index.html loads this optional file after GuiConfig.js;
// on the car it doesn't exist. Served from sim/overlay by fake_mmui.py.
guiConfig.pcLogging = true;
guiConfig.screenNameLabelEnabled = false;

// Desktop browsers aren't Opera 12; give the checks what they look for.
if (!window.opera) {
    window.opera = {
        version: function () { return "12.16"; },
        postError: function () { if (window.console) console.log.apply(console, arguments); }
    };
}

// "SIMTOAST:<text>" frames from the fake MMUI: show a note on screen for a few
// seconds and don't pass them to the HMI (real MMUI never sends these).
(function () {
    var desc = Object.getOwnPropertyDescriptor(WebSocket.prototype, "onmessage");
    if (!desc || !desc.set) { return; }
    function show(text) {
        var el = document.getElementById("simToast");
        if (!el) {
            el = document.createElement("div");
            el.id = "simToast";
            el.style.cssText = "position:absolute;left:40px;right:40px;bottom:24px;z-index:99999;" +
                "padding:10px 14px;border-radius:6px;background:rgba(20,20,20,.92);color:#fff;" +
                "font:16px sans-serif;border:1px solid #c33;pointer-events:none;transition:opacity .3s";
            document.body.appendChild(el);
        }
        el.textContent = "[simulator] " + text;
        el.style.opacity = "1";
        clearTimeout(show.timer);
        show.timer = setTimeout(function () { el.style.opacity = "0"; }, 4000);
    }
    Object.defineProperty(WebSocket.prototype, "onmessage", {
        configurable: true,
        get: function () { return desc.get.call(this); },
        set: function (fn) {
            desc.set.call(this, function (e) {
                if (typeof e.data === "string" && e.data.indexOf("SIMTOAST:") === 0) {
                    show(e.data.slice(9));
                    return;
                }
                return fn.apply(this, arguments);
            });
        }
    });
})();

// Opera 12 fired oTransitionEnd / OTransitionEnd; Chromium fires transitionend.
// Map the old names so "animation finished" callbacks (e.g. the home wheel's
// select-after-highlight) still run.
(function () {
    if (!window.EventTarget) { return; }    // Opera 12 (--presto): has the old names
    var MAP = { otransitionend: "transitionend", transitionend: "transitionend",
                oanimationend: "animationend", animationend: "animationend" };
    function fix(type) {
        var t = MAP[String(type).toLowerCase()];
        return t || type;
    }
    var add = EventTarget.prototype.addEventListener;
    var remove = EventTarget.prototype.removeEventListener;
    EventTarget.prototype.addEventListener = function (type, fn, opt) { return add.call(this, fix(type), fn, opt); };
    EventTarget.prototype.removeEventListener = function (type, fn, opt) { return remove.call(this, fix(type), fn, opt); };
})();

// The CMU renders "Tipperary" from /jci/fonts; a PC doesn't have it installed.
(function () {
    var css = "";
    var faces = [["Tipperary", "normal", "normal", "Tipperary.ttf"],
                 ["Tipperary", "bold", "normal", "TipperaryBold.ttf"],
                 ["Tipperary", "600", "normal", "TipperarySemibold.ttf"],
                 ["Tipperary", "normal", "italic", "TipperaryItalic.ttf"]];
    for (var i = 0; i < faces.length; i++) {
        css += "@font-face{font-family:'" + faces[i][0] + "';font-weight:" + faces[i][1] +
               ";font-style:" + faces[i][2] + ";src:url('/jci/fonts/" + faces[i][3] + "');}";
    }
    var style = document.createElement("style");
    style.appendChild(document.createTextNode(css));
    document.getElementsByTagName("head")[0].appendChild(style);
})();
