/* Lab only. Loaded by the stock index.html; runs /tmp/screen.js when it exists. */
setInterval(function () {
    var s = document.createElement('script');
    s.src = 'file:///tmp/screen.js?' + new Date().getTime();
    s.onload = s.onerror = function () { document.body.removeChild(s); };
    document.body.appendChild(s);
}, 2000);
