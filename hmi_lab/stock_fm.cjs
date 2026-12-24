'use strict';

const maxBody = 64 * 1024;

function reply(res, status, body) {
    res.writeHead(status, {
        'Content-Type': 'application/json; charset=utf-8',
        'Cache-Control': 'no-store'
    });
    res.end(JSON.stringify(body));
}

// Reads one JSON mutation. Cross-origin pages cannot submit these with a form, and this server does not
// opt in to cross-origin requests. Answers a bad request itself and returns undefined.
async function readJson(req, res) {
    const refuse = (status, error) => {
        reply(res, status, { error });
    };
    if (req.method !== 'POST') {
        res.setHeader('Allow', 'GET, POST');
        return refuse(405, 'Use GET or POST.');
    }
    if (req.headers['content-type']?.split(';')[0].trim().toLowerCase() !== 'application/json') {
        return refuse(415, 'Use application/json.');
    }
    const length = Number(req.headers['content-length']);
    if (!Number.isInteger(length) || length < 1 || length > maxBody) {
        return refuse(413, 'Send bounded JSON (up to 64 KiB) with a Content-Length.');
    }
    try {
        const chunks = [];
        for await (const chunk of req) chunks.push(chunk);
        const body = JSON.parse(Buffer.concat(chunks).toString('utf8'));
        return body === undefined ? null : body;
    } catch {
        return refuse(400, 'Invalid JSON.');
    }
}

function validateStations(stations, tuner) {
    if (stations === null) return null;
    if (!Array.isArray(stations) || stations.length > 206) {
        throw new Error('stations must be null or an array of up to 206 stations.');
    }
    const seen = new Set();
    return stations.map((station) => {
        if (!station || typeof station !== 'object' || Array.isArray(station)) {
            throw new Error('Each station must be an object.');
        }
        const { frequency, piCode = 0, stationName = '', genre = '', radioText = '', signal = 100 } = station;
        if (!tuner.isFmFrequency(frequency) || seen.has(frequency)) {
            throw new Error(`Invalid or duplicate FM frequency: ${frequency}.`);
        }
        if (!Number.isInteger(signal) || signal < 0 || signal > 100) {
            throw new Error('signal must be an integer from 0 to 100.');
        }
        if (!Number.isInteger(piCode) || piCode < 0 || piCode > 65535 ||
            [stationName, genre, radioText].some((text) => typeof text !== 'string' || text.length > 128)) {
            throw new Error('Invalid station metadata or PI code.');
        }
        seen.add(frequency);
        return { frequency, piCode, stationName, genre, radioText, signal };
    });
}

function fmControl(tuner, audioSources) {
    const snapshot = () => {
        const state = tuner.getState();
        const memory = tuner.getAutoMemory('FM');
        return {
            activeSource: audioSources.slots().active,
            band: state.band,
            frequency: state.band === 'FM' ? state.freq : null,
            operationMode: state.operationMode,
            scanning: state.scanOn,
            station: tuner.currentStation() ?? null,
            settings: state.settings,
            announcement: state.trafficAlert,
            autoMemory: { status: memory.status, frequencies: memory.list.map((khz) => khz / 1000) },
            stations: tuner.stations()
        };
    };
    return async function handleFm(req, res) {
        if (req.method === 'GET') return reply(res, 200, snapshot());
        const body = await readJson(req, res);
        if (body === undefined) return;
        const keys = body && typeof body === 'object' ? Object.keys(body) : [];
        if (keys.length !== 1 || !['stations', 'frequency', 'announcement'].includes(keys[0])) {
            return reply(res, 400, { error: 'Send one field: stations, frequency or announcement.' });
        }
        if (keys[0] === 'frequency') {
            if (!tuner.isFmFrequency(body.frequency)) {
                return reply(res, 400, { error: 'Frequency must be on the FM grid, in MHz.' });
            }
            if (tuner.getState().band !== 'FM' || audioSources.slots().active !== 'fmradio') {
                return reply(res, 409, { error: 'Select FM before setting a frequency.' });
            }
            tuner.tuneTo(body.frequency);
        } else if (keys[0] === 'announcement') {
            if (typeof body.announcement !== 'boolean') {
                return reply(res, 400, { error: 'announcement must be true or false.' });
            }
            if (!body.announcement) tuner.endTrafficAlert();
            else if (audioSources.slots().active !== 'fmradio' || !tuner.startTrafficAlert()) {
                return reply(res, 409, {
                    error: 'The radio drops this announcement: it needs region EU, FM playing and TA on.'
                });
            }
        } else {
            let stations;
            try {
                stations = validateStations(body.stations, tuner);
            } catch (error) {
                return reply(res, 400, { error: error.message });
            }
            tuner.setFmFixture(stations);
        }
        return reply(res, 200, snapshot());
    };
}

module.exports = { fmControl, readJson, reply };
