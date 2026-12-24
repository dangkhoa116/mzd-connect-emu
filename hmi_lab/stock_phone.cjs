// The other end of the mock phone: /api/phone on the Stock HMI server (--phone-test).
'use strict';

const { readJson, reply } = require('./stock_fm.cjs');

// What the network or the other person does. Buttons of the head unit stay in the GUI.
const ACTIONS = {
    incoming: (calls, body) => calls.receive(body.number),
    cancel: (calls) => calls.ignore(),
    answer: (calls) => calls.remoteAnswer(),
    fail: (calls) => calls.remoteFail(),
    end: (calls) => calls.end()
};

function phoneControl(phoneCalls, mediaInputs) {
    return async function handlePhone(req, res) {
        if (req.method === 'GET') return reply(res, 200, phoneCalls.getState());
        const body = await readJson(req, res);
        if (body === undefined) return;
        const keys = body && typeof body === 'object' ? Object.keys(body) : [];
        if (keys.length === 1 && typeof body.connected === 'boolean') {
            mediaInputs.setPhoneConnected(body.connected);
        } else if (keys.length === 1 && (body.answerMs === null ||
            (Number.isInteger(body.answerMs) && body.answerMs >= 0 && body.answerMs <= 60000))) {
            phoneCalls.config.answerMs = body.answerMs;
        } else if (typeof body?.action === 'string' && Object.hasOwn(ACTIONS, body.action) &&
            keys.every((key) => key === 'action' || (key === 'number' && body.action === 'incoming'))) {
            if (!ACTIONS[body.action](phoneCalls, body)) {
                return reply(res, 409, { error: 'The phone cannot do this now.', state: phoneCalls.getState() });
            }
        } else {
            return reply(res, 400, {
                error: 'Send {"action": incoming (with "number"), cancel, answer, fail or end}, ' +
                    '{"connected": true|false} or {"answerMs": 0..60000 or null}.'
            });
        }
        return reply(res, 200, phoneCalls.getState());
    };
}

module.exports = { phoneControl };
