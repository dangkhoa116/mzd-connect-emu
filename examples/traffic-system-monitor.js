/* SPDX-License-Identifier: MIT
 * Lab telemetry and synthetic layout taps only; original framework/context,
 * Traffic Alert polling, rendering and data callbacks remain unchanged.
 */
(function () {
    "use strict";
    window.SPEEDMAP_SAVED_URL = "file:///tmp/speedmap/cfg.js";
    var errors = [], previous = window.onerror, started = new Date().getTime();
    window.onerror = function (message, url, line) {
        if (errors.length < 16) { errors.push(String(message) + ":" + String(url) + ":" + line); }
        return previous ? previous.apply(this, arguments) : false;
    };
    setInterval(function () {
        var node = document.querySelector(".hlW"), context = "", animations = [], badges, i;
        try { context = String(framework.getCurrentApp()) + "/" + String(framework.getCurrCtxtId()); } catch (e) {}
        badges = document.querySelectorAll(".hlBadge");
        for (i = 0; i < badges.length; i++) {
            animations.push(getComputedStyle(badges[i], null).getPropertyValue("-o-animation-duration"));
        }
        var payload = {milliseconds: new Date().getTime() - started, ua: navigator.userAgent,
            context: context, classes: node ? node.className : "", display: node ? getComputedStyle(node, null).display : "",
            text: node ? node.innerText : "", nodes: document.getElementsByTagName("*").length,
            scripts: document.getElementsByTagName("script").length,
            widgetNodes: node ? node.getElementsByTagName("*").length : 0,
            errors: errors, badgeAnimationDurations: animations};
        var request = new XMLHttpRequest(), timer = setTimeout(function () { request.abort(); }, 3000);
        request.onreadystatechange = function () { if (request.readyState === 4) { clearTimeout(timer); } };
        request.open("POST", "http://127.0.0.1:8768/telemetry", true);
        request.send(JSON.stringify(payload));
    }, 5000);
    setInterval(function () {
        var node = document.querySelector(".hlW");
        if (!node || node.className.indexOf("hlShow") < 0) { return; }
        var event = document.createEvent("MouseEvents");
        event.initMouseEvent("click", true, true, window, 1, 0, 0, 0, 0, false, false, false, false, 0, null);
        node.dispatchEvent(event);
    }, 90000);
})();
