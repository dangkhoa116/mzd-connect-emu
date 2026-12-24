// Run the ScorpAL mock backend beside the existing add-on and ARM labs.
'use strict';

const { spawnSync } = require('node:child_process');
const { createHash } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { parseArgs } = require('node:util');
const { fmControl } = require('./stock_fm.cjs');
const { phoneControl } = require('./stock_phone.cjs');
const { naviControl } = require('./stock_navi.cjs');
const { projectionControl } = require('./stock_projection.cjs');

const upstream = 'https://github.com/ScorpAL/mzd-emu.git';
const revision = '57e3cc28b5e61771f032cb96c359847f407e77e3';
const adapter = path.join(__dirname, 'stock_lab.patch');
const local = path.resolve(__dirname, '../local/stock-lab');
const host = '127.0.0.1';

function run(command, args, cwd) {
    const result = spawnSync(command, args, { cwd, stdio: 'inherit' });
    if (result.error) throw result.error;
    if (result.status !== 0) throw new Error(`${command} ${args[0]} failed (${result.status})`);
}

function prepare() {
    // A changed adapter gets a fresh installation. Publish only a completed cache.
    const hash = createHash('sha256').update(fs.readFileSync(adapter)).digest('hex').slice(0, 12);
    const installed = path.join(local, `${revision}-${hash}`);
    if (fs.existsSync(installed)) return installed;
    fs.mkdirSync(local, { recursive: true });
    const staging = fs.mkdtempSync(path.join(local, 'setup-'));
    try {
        run('git', ['init', '--quiet'], staging);
        run('git', ['fetch', '--quiet', '--depth', '1', upstream, revision], staging);
        run('git', ['checkout', '--quiet', '--detach', revision], staging);
        run('git', ['apply', '--index', '--unidiff-zero', adapter], staging);
        const npmArgs = ['ci', '--omit=dev', '--ignore-scripts', '--no-audit', '--no-fund'];
        // npm is a .cmd shim on Windows. All arguments here are fixed.
        if (process.platform === 'win32') run('cmd.exe', ['/d', '/c', 'npm', ...npmArgs], staging);
        else run('npm', npmArgs, staging);
        try {
            fs.renameSync(staging, installed);
        } catch (error) {
            if (!fs.existsSync(installed)) throw error;
        }
        return installed;
    } finally {
        fs.rmSync(staging, { recursive: true, force: true });
    }
}

async function start() {
    const { values } = parseArgs({
        options: {
            'firmware-root': { type: 'string' },
            profile: { type: 'string' },
            'state-dir': { type: 'string' },
            port: { type: 'string', default: '8801' },
            'fm-test': { type: 'boolean' },
            'phone-test': { type: 'boolean' },
            'navi-test': { type: 'boolean' },
            'projection-test': { type: 'boolean' },
            'test-region': { type: 'string' },
            help: { type: 'boolean' }
        }
    });
    if (values.help) {
        console.log('node hmi_lab/stock_lab.cjs [--firmware-root DIR] [--profile FILE.json] ' +
            '[--state-dir DIR] [--port 8801] [--fm-test] [--phone-test] [--navi-test] [--projection-test] ' +
            '[--test-region EU]');
        return;
    }
    const port = Number(values.port);
    if (!/^\d+$/.test(values.port) || port > 65535) throw new Error('Use a port from 0 to 65535.');
    const root = values['firmware-root'] || process.env.CMU_FIRMWARE_ROOT || path.join(__dirname, 'rootfs');
    const firmware = path.resolve(root, 'jci');
    if (!fs.existsSync(firmware)) throw new Error(`Firmware directory missing: ${firmware}`);
    const jci = fs.realpathSync(firmware);
    for (const file of ['gui/index.html', 'gui/common/js/GuiConfig.js', 'version.ini',
        'settings/configurations/maz_cmu-root.xml']) {
        if (!fs.existsSync(path.join(jci, file))) throw new Error(`Full firmware tree required (missing jci/${file}).`);
    }
    const guiConfigPath = path.join(jci, 'gui/common/js/GuiConfig.js');
    const guiConfig = fs.readFileSync(guiConfigPath, 'utf8');
    const guiSockets = { 2700: 'guiifm', 2766: 'dbapi', 2800: 'appsdk' };
    for (const old of Object.keys(guiSockets)) {
        if (!guiConfig.includes(`:${old}`)) throw new Error(`Unrecognized GUI socket in ${guiConfigPath} (expected ${old}).`);
    }

    const profile = values.profile ? fs.realpathSync(values.profile) : null;
    const key = createHash('sha256').update(JSON.stringify([jci, profile])).digest('hex').slice(0, 16);
    const state = path.resolve(values['state-dir'] || path.join(local, 'state', key));
    const source = prepare();
    process.env.MZD_JCI_DIR = jci;
    process.env.MZD_USER_SETTINGS = path.join(state, 'user-settings.json');
    process.env.MZD_EMU_STATE = path.join(state, 'emulator-state.json');

    const fromSource = (file) => require(path.join(source, file));
    if (values['test-region']) {
        // The region belongs to the firmware image. A test may read another one, for the radio's EU functions;
        // the GUI files stay those of the image.
        const { regionData } = fromSource('server/vehicle/tables.js');
        const entry = regionData.enum.find((candidate) => candidate.name === values['test-region']);
        if (!entry) throw new Error(`Unknown region ${values['test-region']}.`);
        fromSource('server/vehicle/region.js').readRegion = () => entry;
        console.log(`Region ${entry.name} replaces the region of the firmware (test only).`);
    }
    const vehicle = fromSource('server/mmui/services/vehicleState.js');
    if (profile) {
        const view = vehicle.loadValue(JSON.parse(fs.readFileSync(profile, 'utf8')), { jciDir: jci });
        view.warnings.forEach((warning) => console.warn(warning));
    } else {
        vehicle.load({ jciDir: jci, env: {} });
        // Only a USB hub of scheme 4 carries CarPlay and Android Auto.
        if (values['projection-test']) {
            vehicle.loadValue({ headUnit: { carPlayAndroidAuto: true } }, { jciDir: jci });
        }
    }

    const version = fs.readFileSync(path.join(jci, 'version.ini'), 'utf8');
    if (!version.includes('74.00.324"') || !version.includes('cmu150_EU"')) {
        console.log('Firmware differs from the source model (74.00.324 EU). Menu behavior may vary.');
    }
    const view = vehicle.current();
    console.log(`Vehicle: ${view.derived.model.name}, region ${view.derived.region.guiString}`);

    const runtime = fromSource('server/config/runtime.json');
    const ui = fromSource('server/ui-server.js');
    ui.CONFIG.mounts.find((mount) => mount.prefix === '/jci/').dir = jci;
    const server = ui.createServer();
    const serveUpstream = server.listeners('request')[0];
    server.removeListener('request', serveUpstream);
    const { createMmuiServers } = fromSource('server/mmui-server.js');
    const backend = await createMmuiServers({
        host,
        ports: { guiifm: 0, dbapi: 0, appsdk: 0, control: 0 }
    });
    const config = guiConfig.replace(/:(2700|2766|2800)\b/g,
        (_match, old) => `:${backend.ports[guiSockets[old]]}`);
    runtime.controlPort = backend.ports.control;
    const controls = {};
    if (values['fm-test']) controls['/api/fm'] = fmControl(
        fromSource('server/mmui/services/tuner.js'),
        fromSource('server/mmui/services/audioSourceManager.js')
    );
    if (values['phone-test']) controls['/api/phone'] = phoneControl(
        fromSource('server/mmui/services/phoneCalls.js'),
        fromSource('server/mmui/services/mediaInputs.js')
    );
    if (values['navi-test']) controls['/api/navi'] = naviControl(
        fromSource('server/mmui/services/naviUnit.js')
    );
    if (values['projection-test']) controls['/api/projection'] = projectionControl(
        fromSource('server/mmui/services/projection.js')
    );
    server.on('request', (req, res) => {
        const pathname = req.url.split('?')[0];
        if (Object.hasOwn(controls, pathname)) {
            controls[pathname](req, res).catch((error) => {
                console.error(`Test control ${pathname}:`, error);
                if (res.headersSent) res.destroy();
                else res.writeHead(500).end();
            });
            return;
        }
        if (pathname === '/jci/gui/common/js/GuiConfig.js') {
            res.writeHead(200, { 'Content-Type': 'application/javascript; charset=utf-8',
                'Cache-Control': 'no-store' });
            res.end(config);
            return;
        }
        serveUpstream(req, res);
    });
    try {
        await new Promise((resolve, reject) => {
            server.once('error', reject);
            server.listen(port, host, resolve);
        });
    } catch (error) {
        await backend.close();
        throw error;
    }
    function stop() {
        server.close();
        backend.close().finally(() => process.exit(0));
    }
    process.once('SIGINT', stop);
    process.once('SIGTERM', stop);
    console.log(`Stock HMI: http://${host}:${server.address().port}/`);
    console.log(`Saved settings and media state: ${state}`);
}

start().catch((error) => {
    const details = error.errors || [error.message];
    details.forEach((message) => console.error(message));
    process.exitCode = 1;
});
