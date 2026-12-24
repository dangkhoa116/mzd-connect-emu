/* hello: the template add-on for the Mazda Connect dev environment
 * (dangkhoa116, MIT License). Copy sim/addons/hello/ to start a new app; the
 * simulator picks the folder up on the next page load (see sim/DEV.md).
 *
 * It shows the patterns every add-on needs:
 *   1. an entry in the Applications list -- wrap the system app's list builder
 *      and its select callback (the same hooks the TPMS add-on uses)
 *   2. a panel over the HMI -- plain absolute divs, high z-index
 *   3. causing a real navigation -- framework.sendEventToMmui(), the same call
 *      the HMI's own buttons make; the fake MMUI answers it like the car would
 *   4. reading the simulator's control API -- same origin as the page, so the
 *      panel doubles as a console of everything the screen sends. On the car
 *      those /api calls fail and the app carries on; the rest is car-shaped.
 *
 * Written for the HMI's Opera 12: var/function only, XHR instead of fetch.
 */
(function () {
    "use strict";

    var TITLE = "Dev Hello";

    // ------------------------------------------------------------ 1. list entry
    var ITEM = {
        appData: { appName: "hello", isVisible: true, audioSourceId: "None", mmuiEvent: "" },
        text1: TITLE, disabled: false, itemStyle: "style01", hasCaret: false
    };

    // The system app is created some time after boot; hook it once it exists.
    function hookSystem() {
        var app = null;
        try { app = framework.getAppInstance("system"); } catch (e) { app = null; }
        if (!app || !app._contextTable || !app._contextTable.Applications) { return false; }
        if (app._helloHooked) { return true; }

        var origBuild = app._buildApplicationsDataList;
        app._buildApplicationsDataList = function () {
            var list = origBuild.apply(this, arguments);
            try {
                if (this._currentContext && this._currentContext.ctxtId === "Applications") {
                    list.items.push(ITEM);
                    list.itemCount = list.items.length;
                }
            } catch (e) { /* stock list */ }
            return list;
        };

        var props = app._contextTable.Applications.controlProperties.List2Ctrl;
        var origSelect = props.selectCallback;
        props.selectCallback = function (listCtrl, appData) {
            if (appData && appData.appName === "hello") { show(true); return; }
            return origSelect.apply(this, arguments);
        };

        app._helloHooked = true;
        return true;
    }

    // ------------------------------------------------------------ 2. the panel
    var panel = null, log = null, seen = 0, polling = false;

    function make(tag, cls, parent, text) {
        var el = document.createElement(tag);
        el.className = cls || "";
        if (text !== undefined) { el.appendChild(document.createTextNode(text)); }
        (parent || document.body).appendChild(el);
        return el;
    }

    function build() {
        panel = make("div", "helloPanel");
        make("div", "helloTitle", panel, TITLE);
        var bar = make("div", "helloBar", panel);
        var nav = make("div", "helloBtn", bar, "Go to Communication");
        nav.onclick = function () {
            // 3. the real thing: the same event the HMI sends for a tap on the
            // home wheel. The fake MMUI answers it (and /api/events shows it).
            framework.sendEventToMmui("system", "SelectCommunication");
            show(false);
        };
        var close = make("div", "helloBtn", bar, "Close");
        close.onclick = function () { show(false); };
        make("div", "helloHint", panel,
             "Everything the screen sends (newest first, simulator only):");
        log = make("div", "helloLog", panel);
    }

    function show(on) {
        panel.style.display = on ? "block" : "none";
        if (on && !polling) { polling = true; poll(); }
    }

    // ------------------------------------------------------------ 4. control API
    function api(method, path, fn) {
        try {
            var x = new XMLHttpRequest();
            x.open(method, path, true);
            x.onreadystatechange = function () {
                if (x.readyState === 4 && fn) {
                    var d = null;
                    try { d = x.status === 200 ? JSON.parse(x.responseText) : null; }
                    catch (e) { d = null; }
                    fn(d);
                }
            };
            x.send(null);
        } catch (e) { /* not the simulator: fine */ }
    }

    function poll() {
        if (!panel || panel.style.display !== "block") { polling = false; return; }
        api("GET", "/api/events?since=" + seen, function (d) {
            if (!d) { polling = false; return; }       // e.g. on the car
            seen = d.next;
            for (var i = 0; i < d.events.length; i++) {
                var ev = d.events[i].msg || {};
                var row = document.createElement("div");
                row.className = "helloRow";
                row.appendChild(document.createTextNode(
                    (ev.uiaId || "?") + " / " + (ev.eventId || ev.msgId || "?")));
                log.insertBefore(row, log.firstChild);   // newest on top
            }
            while (log.childNodes.length > 8) { log.removeChild(log.lastChild); }
            setTimeout(poll, 2000);
        });
    }

    // ------------------------------------------------------------ start
    function start() {
        if (!document.body || !window.framework) { setTimeout(start, 200); return; }
        if (!hookSystem()) { setTimeout(start, 1000); return; }
        build();
        setInterval(function () {          // close when the HMI leaves Applications
            if (panel && panel.style.display === "block") {
                try {
                    if (framework.getCurrentApp() !== "system" ||
                        framework.getCurrCtxtId() !== "Applications") { show(false); }
                } catch (e) { /* framework busy */ }
            }
        }, 1000);
    }
    setTimeout(start, 200);
})();
