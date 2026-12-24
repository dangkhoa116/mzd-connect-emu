// The phone with CarPlay or Android Auto: /api/projection on the Stock HMI server (--projection-test).
'use strict';

const { readJson, reply } = require('./stock_fm.cjs');

// Each request sets one field.
const FIELDS = {
    connect: (unit, value) => unit.connect(value?.kind, value?.name ?? 'Test Phone'),
    disconnect: (unit, value) => value === true && unit.disconnect(),
    display: (unit, value) => unit.setDisplay(value),
    statusBar: (unit, value) => unit.setStatusBar(value),
    play: (unit, value) => value === true && unit.play(),
    fail: (unit, value) => value === true && unit.fail()
};

function projectionControl(projection) {
    return async function handleProjection(req, res) {
        if (req.method !== 'GET') {
            const body = await readJson(req, res);
            if (body === undefined) return;
            const keys = body && typeof body === 'object' ? Object.keys(body) : [];
            if (keys.length !== 1 || !Object.hasOwn(FIELDS, keys[0])) {
                return reply(res, 400, { error: `Send one field: ${Object.keys(FIELDS).join(', ')}.` });
            }
            if (!FIELDS[keys[0]](projection, body[keys[0]])) {
                return reply(res, 409, {
                    error: 'Invalid value, or not possible in this state.',
                    state: projection.getState()
                });
            }
        }
        return reply(res, 200, projection.getState());
    };
}

module.exports = { projectionControl };
