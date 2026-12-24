// The navigation unit behind the GUI: /api/navi on the Stock HMI server (--navi-test).
'use strict';

const { readJson, reply } = require('./stock_fm.cjs');

// Each request sets one field.
const FIELDS = {
    card: (unit, value) => unit.setCard(value),
    location: (unit, value) => unit.setLocation(value),
    turn: (unit, value) => unit.setTurn(value),
    addressNotFound: (unit, value) => value === true && unit.addressNotFound()
};

function naviControl(naviUnit) {
    return async function handleNavi(req, res) {
        if (req.method !== 'GET') {
            const body = await readJson(req, res);
            if (body === undefined) return;
            const keys = body && typeof body === 'object' ? Object.keys(body) : [];
            if (keys.length !== 1 || !Object.hasOwn(FIELDS, keys[0])) {
                return reply(res, 400, { error: `Send one field: ${Object.keys(FIELDS).join(', ')}.` });
            }
            if (!FIELDS[keys[0]](naviUnit, body[keys[0]])) {
                return reply(res, 409, {
                    error: 'Invalid value, or the navigation does not run (it needs a valid card).',
                    state: naviUnit.getState()
                });
            }
        }
        return reply(res, 200, naviUnit.getState());
    };
}

module.exports = { naviControl };
