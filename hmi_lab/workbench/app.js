'use strict';
const $ = s => document.querySelector(s);
const frame = $('#hmi');
let revision, cursor = 0, rows = [], paused = false, hasHmi = false, missingReload = false;
let catalogKey = '', vehicleKey = '';
async function api(path, body) {
    const response = await fetch('/api/' + path, body === undefined ? {} : {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || response.statusText);
    return result;
}
function notice(text) {
    $('#notice').textContent = text; $('#notice').hidden = false;
    clearTimeout(notice.timer); notice.timer = setTimeout(() => $('#notice').hidden = true, 6000);
}
function task(fn) { return (...args) => {
    try { return Promise.resolve(fn(...args)).catch(e => notice(e.message)); }
    catch (e) { notice(e.message); }
}; }
function log(src, msg) {
    rows.push({t: Date.now() / 1000, src, msg});
    if (rows.length > 1000) rows.splice(0, rows.length - 1000);
    if (!paused) renderLog();
}
function renderLog() {
    const term = $('#filter').value.toLowerCase(), source = $('#source').value;
    const visible = rows.filter(e => (!source || e.src === source) && JSON.stringify(e.msg).toLowerCase().includes(term));
    $('#events').textContent = visible.map(e => new Date(e.t * 1000).toLocaleTimeString() + ' [' + e.src + '] ' + JSON.stringify(e.msg)).join('\n');
    $('#count').textContent = rows.length + ' / 1000';
    $('#events').scrollTop = $('#events').scrollHeight;
}
function reload() {
    if (!hasHmi) { missingReload = true; return; }
    frame.src = '/jci/gui/index.html';
    log('console', {reload: 'HMI', time: new Date().toISOString()});
}
$('#reload').onclick = reload;
$('#clear').onclick = () => { rows = []; renderLog(); };
$('#pause').onclick = () => { paused = !paused; $('#pause').textContent = paused ? 'Tiếp tục' : 'Tạm dừng'; if (!paused) renderLog(); };
$('#filter').oninput = renderLog; $('#source').onchange = renderLog;
$('#export').onclick = () => {
    const url = URL.createObjectURL(new Blob([JSON.stringify(rows, null, 2)], {type: 'application/json'}));
    const a = document.createElement('a'); a.href = url; a.download = 'mzd-events.json'; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
};
// Deliver actual key events to the HMI's own Multicontroller listeners, including
// capture handlers in add-ons. Home uses the framework event the stock Home uses.
function commander(action) {
    const win = frame.contentWindow;
    if (!hasHmi || !win || !win.framework) throw new Error('HMI chưa sẵn sàng. Đợi khởi động xong.');
    if (action === 'home') win.framework.sendEventToMmui('system', 'Global.IntentHome');
    else {
        const keys = {ccw: [78, 'n'], cw: [77, 'm'], up: [38, 'ArrowUp'],
            down: [40, 'ArrowDown'], left: [37, 'ArrowLeft'], right: [39, 'ArrowRight'],
            enter: [13, 'Enter'], back: [8, 'Backspace']};
        const [code, key] = keys[action];
        const target = win.document.activeElement || win.document.body;
        for (const type of ['keydown', 'keyup']) {
            const event = new win.KeyboardEvent(type, {key, code: key, bubbles: true, cancelable: true,
                keyCode: code, which: code});
            target.dispatchEvent(event);
        }
    }
    log('commander', {action});
}
document.querySelectorAll('[data-key]').forEach(b => b.onclick = task(() => commander(b.dataset.key)));
const shortcuts = {ArrowLeft: 'ccw', ArrowRight: 'cw', ArrowUp: 'up', ArrowDown: 'down', Enter: 'enter', Escape: 'back', Backspace: 'back', h: 'home', H: 'home', n: 'ccw', N: 'ccw', m: 'cw', M: 'cw'};
function shortcut(e) {
    if (/INPUT|SELECT|TEXTAREA|BUTTON/.test(e.target.tagName) || e.target.isContentEditable || e.ctrlKey || e.altKey || e.metaKey) return;
    const action = shortcuts[e.key];
    if (!action) return;
    e.preventDefault(); task(() => commander(action))();
}
window.addEventListener('keydown', shortcut);
// A same-origin frame keeps the original HMI viewport and isolates its CSS.
frame.addEventListener('load', () => {
    const win = frame.contentWindow;
    win.addEventListener('keydown', e => {
        // Arrow/Enter/Backspace already go through the HMI's native handlers.
        if (e.key !== 'Escape' && e.key !== 'h' && e.key !== 'H') return;
        shortcut(e);
    });
    win.addEventListener('error', e => log('console', {error: e.message, file: e.filename, line: e.lineno}));
    win.addEventListener('unhandledrejection', e => log('console', {error: String(e.reason)}));
    for (const level of ['log', 'info', 'warn', 'error']) {
        const original = win.console[level].bind(win.console);
        win.console[level] = (...args) => {
            original(...args);
            log('console', {level, text: args.map(x => {try {return typeof x === 'string' ? x : JSON.stringify(x);} catch (_) {return String(x);}}).join(' ')});
        };
    }
    vehicleKey = ''; // resend current feed to add-ons after every load
});
document.querySelectorAll('[data-goto]').forEach(b => b.onclick = task(async () => {
    const [uia, ctxt] = b.dataset.goto.split('/'); await api('goto', {uia, ctxt});
}));
function addons(state) {
    const key = JSON.stringify([state.stock, state.addons]);
    if (key === catalogKey) return;
    catalogKey = key; $('#addons').replaceChildren();
    if (!state.addons.length) $('#addons').textContent = 'Chưa có add-on. Thêm thư mục vào sim/addons/.';
    for (const addon of state.addons) {
        const label = document.createElement('label'); label.className = 'addon';
        const name = document.createElement('span'); name.textContent = addon.name;
        const input = document.createElement('input'); input.type = 'checkbox'; input.checked = addon.enabled;
        input.disabled = state.stock || !!addon.error; input.setAttribute('aria-label', addon.name);
        input.onchange = task(async () => {
            try {
                await api('dev/addons', {id: addon.id, enabled: input.checked});
                const state = await api('dev/state'); revision = state.revision; reload();
            }
            catch (e) { input.checked = !input.checked; throw e; }
        });
        label.append(name, input); if (addon.error) label.title = addon.error;
        $('#addons').append(label);
    }
}
$('#vehicle').onsubmit = task(async e => {
    e.preventDefault(); const data = Object.fromEntries([...new FormData(e.target)].map(([k, v]) => [k, Number(v)]));
    await api('vehicle', data); notice('Đã cập nhật feed xe / GPS cho add-on.');
});
$('#radio').onsubmit = task(async e => {e.preventDefault(); await api('radio', {freq: Number(e.target.elements.freq.value)});});
$('#message').onsubmit = task(async e => {e.preventDefault(); await api('send', JSON.parse(e.target.querySelector('textarea').value));});
document.querySelectorAll('[data-tpms]').forEach(b => b.onclick = task(async () => {
    const action = b.dataset.tpms;
    if (action === 'normal') await api('tpms', {reset: true});
    if (action === 'offline') await api('tpms', {connected: false});
    if (action === 'low') await api('tpms', {frame: '55 AA 14 11 0E 16 16 16'});
    if (action === 'hot') await api('tpms', {frame: '55 AA 77 88 50 1A 1C 1B'});
    log('console', {tpms: action});
}));
let initializedVehicle = false;
async function poll() {
    try {
        const [state, events] = await Promise.all([api('dev/state'), api('events?direction=all&since=' + cursor)]);
        $('#connection').textContent = state.sessions ? state.sessions + ' HMI kết nối' : 'Backend sẵn sàng · chưa có HMI kết nối';
        const wasHmi = hasHmi; hasHmi = state.hmi; $('#missing').hidden = hasHmi;
        addons(state);
        if (!initializedVehicle) {
            for (const [key, value] of Object.entries(state.vehicle)) $('#vehicle').elements[key].value = value;
            initializedVehicle = true;
        }
        if (revision && revision !== state.revision && $('#auto').checked) reload();
        revision = state.revision;
        if ((!wasHmi && hasHmi) || missingReload) { missingReload = false; reload(); }
        if (events.next < cursor) {cursor = 0;} else {
            cursor = events.next;
            rows.push(...events.events); if (rows.length > 1000) rows = rows.slice(-1000);
            if (!paused) renderLog();
        }
        const currentVehicle = JSON.stringify(state.vehicle);
        if (vehicleKey !== currentVehicle && hasHmi) {
            const win = frame.contentWindow;
            win.MZD_VEHICLE = state.vehicle;
            win.dispatchEvent(new win.CustomEvent('mzd:vehicle', {detail: state.vehicle}));
            vehicleKey = currentVehicle;
        }
    } catch (e) { $('#connection').textContent = 'Mất kết nối backend · đang thử lại'; }
    setTimeout(poll, 1500);
}
poll();
