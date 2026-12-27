// Runs the real SDK bundle in a stand-in browser. fetch is a stub, so nothing
// leaves the machine. Run with: npm test
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const vm = require('node:vm');
const esbuild = require('esbuild');

const bundle = esbuild.buildSync({
  entryPoints: [path.join(__dirname, '../src/index.ts')],
  bundle: true, write: false, format: 'iife', target: 'es2020',
}).outputFiles[0].text;

const KEY = 'vp_site_' + 'a'.repeat(40);
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

function browser({ reply, register, blockStorage = false, window: overrides = {} } = {}) {
  const handlers = {};
  const calls = [];
  let clock = 1.8e12;
  const add = (type, fn) => { (handlers[type] ??= new Set()).add(fn); };
  const remove = (type, fn) => { handlers[type]?.delete(fn); };
  const element = () => ({ style: {}, setAttribute() {}, appendChild() {}, getContext: () => null });
  const w = {
    Date: class extends Date { static now() { return clock; } },
    document: {
      addEventListener: add, removeEventListener: remove, createElement: element, body: element(),
      querySelector: () => null, querySelectorAll: () => [], readyState: 'complete', currentScript: null,
    },
    navigator: { userAgent: 'Mozilla/5.0 Chrome/143.0.0.0', platform: 'Win32', webdriver: false, plugins: [1], maxTouchPoints: 0 },
    fetch: async (url, init) => {
      const route = String(url).replace(/^https?:\/\/[^/]+/, '');
      const body = init?.body ? JSON.parse(init.body) : {};
      calls.push({ route, body, headers: init?.headers });
      if (route === '/api/signing/register') {
        if (register) return register();
        return { ok: true, status: 200, json: async () => ({ registered: true, expiresAt: Date.now() + 9e5 }) };
      }
      return reply ? reply(route, init) : { ok: true, status: 200, json: async () => ({}) };
    },
    console: { log() {}, warn() {}, error() {}, debug() {} },
    setTimeout, clearTimeout, setInterval: () => 1, clearInterval() {}, AbortController,
    addEventListener: add, removeEventListener: remove, performance, crypto: globalThis.crypto,
    TextEncoder, URL, btoa, atob, screen: { width: 1200, height: 800 }, chrome: {},
    innerWidth: 1200, innerHeight: 700, outerWidth: 1200, outerHeight: 800, screenX: 40, screenY: 40,
    ...overrides,
  };
  const kept = {};
  Object.defineProperty(w, 'sessionStorage', {
    get() {
      if (blockStorage) throw new Error('SecurityError');
      return { getItem: (k) => kept[k] ?? null, setItem: (k, v) => { kept[k] = String(v); } };
    },
  });
  w.window = w; w.self = w; w.top = w;
  vm.createContext(w);
  vm.runInContext(bundle, w);
  const target = { tagName: 'BUTTON', getBoundingClientRect: () => ({ left: 0, top: 0, width: 50, height: 20 }) };
  const fire = (type, e) => {
    clock += 60;
    for (const fn of [...(handlers[type] || [])]) fn({ type, isTrusted: true, timeStamp: clock, target, ...e });
  };
  const point = (x, y, real = true) => ({
    pointerType: 'mouse', clientX: x, clientY: y, screenX: real ? x + 40 : x, screenY: real ? y + 130 : y,
  });
  return {
    sdk: w.VeilProof, calls, fire, point,
    move(n = 40) { for (let i = 0; i < n; i++) fire('pointermove', point(i * 5, i * 3)); },
    type(n, holdMs) {
      for (let i = 0; i < n; i++) {
        const key = { key: 'a', code: 'KeyA', keyCode: 65, repeat: false };
        fire('keydown', { ...key, timeStamp: clock });
        fire('keyup', { ...key, timeStamp: clock - 60 + holdMs });
      }
    },
    sentTo: (route) => calls.filter((c) => c.route === route),
  };
}

const allow = async () => ({ ok: true, status: 200, json: async () => ({ action: 'allow', risk_score: 5, verification_token: 't' }) });
const init = (b, extra) => b.sdk.init({ apiKey: KEY, endpoint: 'http://stub.invalid', ...extra });

test('telemetry on: raw events are sent', async () => {
  const b = browser();
  init(b);
  b.move(260);
  b.sdk.destroy();
  await wait(50);
  assert.ok(b.sentTo('/api/telemetry').length >= 2);
  assert.equal(b.sentTo('/api/session/end').length, 1);
});

test('disableTelemetry: no raw event ever leaves, before or after destroy()', async () => {
  const b = browser({ reply: allow });
  init(b, { disableTelemetry: true });
  b.move(260);
  const { decision } = await b.sdk.getToken();
  b.sdk.destroy();
  await wait(50);
  assert.equal(decision.action, 'allow');
  assert.deepEqual([...new Set(b.calls.map((c) => c.route))].sort(), ['/api/predict', '/api/signing/register']);
  // The decision still used the local history.
  assert.ok(b.sentTo('/api/predict')[0].body.event_count > 200);
});

for (const [name, reply] of [
  ['server error', async () => ({ ok: false, status: 500, json: async () => ({ detail: 'Prediction failed' }) })],
  ['rate limit', async () => ({ ok: false, status: 429, json: async () => ({ detail: 'Too many requests' }) })],
  ['network down', async () => { throw new Error('Failed to fetch'); }],
]) {
  test(`${name}: reported as unavailable, not as a bot`, async () => {
    const b = browser({ reply });
    init(b, { disableTelemetry: true });
    const { token, decision, error } = await b.sdk.getToken();
    assert.equal(token, null);
    assert.ok(error);
    assert.equal(decision.verdict, 'unavailable');
    assert.equal(decision.action, 'allow');
  });
}

test('a computer with a wrong clock still signs with the right time', async () => {
  const serverTime = 1.8e12 - 40 * 60_000; // the visitor is 40 minutes ahead
  const b = browser({
    reply: allow,
    register: async () => ({ ok: true, status: 200, json: async () => ({ registered: true, expiresAt: serverTime + 30 * 60_000, serverTime }) }),
  });
  init(b, { disableTelemetry: true });
  await b.sdk.getToken();
  const signedAt = Number(b.sentTo('/api/predict')[0].headers['X-VeilProof-Timestamp']);
  assert.ok(Math.abs(signedAt - serverTime) < 60_000);
  assert.equal(b.sentTo('/api/signing/register').length, 1); // not treated as expired
});

for (const [name, fail] of [
  ['one dropped connection', async () => { throw new Error('Failed to fetch'); }],
  ['a server restart', async () => ({ ok: false, status: 503, json: async () => ({}) })],
  ['a signing key the server does not know', async () => ({ ok: false, status: 401, json: async () => ({ detail: { error_code: 'signing_required' } }) })],
]) {
  test(`${name} is retried once and then works`, async () => {
    let n = 0;
    const b = browser({ reply: async () => (n++ ? allow() : fail()) });
    init(b, { disableTelemetry: true });
    const { token, decision } = await b.sdk.getToken();
    assert.deepEqual([token, decision.action, n], ['t', 'allow', 2]);
  });
}

test("onError: 'block' keeps the strict behaviour for sites that want it", async () => {
  const b = browser({ reply: async () => { throw new Error('down'); } });
  init(b, { disableTelemetry: true, onError: 'block' });
  const { decision } = await b.sdk.getToken();
  assert.deepEqual([decision.action, decision.verdict, decision.risk_score], ['block', 'unavailable', 100]);
});

test('a throwing callback is not called twice', async () => {
  const b = browser({ reply: allow });
  init(b, { disableTelemetry: true });
  let times = 0;
  b.sdk.getDecision(() => { times++; throw new Error('bug in the host page'); });
  await wait(50);
  assert.equal(times, 1);
});

test('works when the visitor blocks storage', async () => {
  const b = browser({ reply: allow, blockStorage: true });
  init(b, { disableTelemetry: true });
  assert.equal((await b.sdk.getToken()).token, 't');
  assert.match(b.sdk.getSessionId(), /^[0-9a-f-]{36}$/);
});

async function inputFields(act) {
  const b = browser({ reply: allow });
  init(b, { disableTelemetry: true });
  act(b);
  await b.sdk.getToken();
  return b.sentTo('/api/predict')[0].body;
}

test('a real mouse and real fingers raise no input flags', async () => {
  const sent = await inputFields((b) => {
    for (const x of [0, 400, 900]) {
      for (let i = 0; i < 15; i++) b.fire('pointermove', b.point(x + i, i));
      b.fire('pointerdown', b.point(x + 15, 15));
    }
    b.type(12, 55);
  });
  assert.deepEqual([sent.travel_click_count, sent.travel_click_jumps], [2, 0]);
  assert.deepEqual([sent.key_dwell_count, sent.key_dwell_instant], [12, 0]);
  assert.ok(!sent.automation_signals.includes('input_not_from_device'));
});

test('jumping pointer, instant keys and injected clicks are reported', async () => {
  const sent = await inputFields((b) => {
    for (const x of [0, 400, 900]) {
      b.fire('pointermove', b.point(x, 10, false));
      b.fire('pointerdown', b.point(x, 10, false));
    }
    b.type(12, 3);
  });
  assert.deepEqual([sent.travel_click_count, sent.travel_click_jumps], [2, 2]);
  assert.deepEqual([sent.key_dwell_count, sent.key_dwell_instant], [12, 12]);
  assert.ok(sent.automation_signals.includes('input_not_from_device'));
});

test('a faked page size is noticed, real windows and fullscreen are not', () => {
  const signals = (window) => {
    const b = browser({ window });
    init(b, { disableTelemetry: true });
    return b.sdk.getSessionMeta().automationSignals;
  };
  const size = { innerWidth: 1280, innerHeight: 720, outerWidth: 1280, outerHeight: 720 };
  const screen = { width: 1280, height: 720, availLeft: 0, availTop: 0 };
  const seen = (window) => signals(window).includes('coherence_emulated_window');
  assert.equal(seen({ ...size, screen, screenX: 10, screenY: 10 }), true);
  assert.equal(seen({ ...size, screen, screenX: 0, screenY: 0 }), false); // F11
  assert.equal(seen({ ...size, screen: { ...screen, availLeft: 1920 }, screenX: 1920, screenY: 0 }), false); // F11, second monitor
  assert.equal(seen({ ...size, screen, innerHeight: 600, screenX: 10, screenY: 10 }), false); // ordinary window
});

test('fullscreen is not mistaken for injected clicks', async () => {
  const b = browser({ reply: allow, window: { screenX: 0, screenY: 0, innerHeight: 800 } });
  init(b, { disableTelemetry: true });
  for (const x of [0, 400, 900]) b.fire('pointerdown', b.point(x, 10, false));
  await b.sdk.getToken();
  assert.ok(!b.sentTo('/api/predict')[0].body.automation_signals.includes('input_not_from_device'));
});

test('fields set by a script are counted once each, typed ones are not', async () => {
  const sent = await inputFields((b) => {
    const [first, second, typed] = [{}, {}, {}];
    for (const target of [first, first, second]) b.fire('input', { target, isTrusted: false });
    b.fire('input', { target: typed });
    b.fire('pointerdown', b.point(300, 200));
  });
  assert.equal(sent.scripted_fields, 2);
  assert.equal(sent.first_click_unmoved, true);
});

test('texts injected into several fields at once are reported, typing is not', async () => {
  const insert = (target, data, extra) => ({ target, inputType: 'insertText', data, ...extra });
  const bot = await inputFields((b) => {
    for (const text of ['Jordan Lee', 'a@b.co', 'Hello']) b.fire('input', insert({}, text));
  });
  assert.deepEqual([bot.field_burst, bot.scripted_fields], [3, 3]);
  const person = await inputFields((b) => {
    for (const field of [{}, {}, {}]) {
      b.type(1, 60);
      b.fire('input', insert(field, 'a'));
      b.fire('input', { target: field, inputType: 'insertFromPaste', data: 'pasted text' });
      b.fire('input', { target: field }); // browser autofill
    }
  });
  assert.deepEqual([person.field_burst, person.scripted_fields], [0, 0]);
});

for (const [name, scale] of [['100%', 1], ['125%', 1.25], ['150% with 110% zoom', 1.65]]) {
  test(`a real mouse stays on the pixel grid at ${name}`, async () => {
    const walk = async (step) => {
      const b = browser({ reply: allow, window: { devicePixelRatio: scale } });
      init(b, { disableTelemetry: true });
      for (let i = 0; i < 40; i++) b.fire('pointermove', b.point(10.4 + step(i) / scale, 20.2 + step(i * 2) / scale));
      await b.sdk.getToken();
      return b.sentTo('/api/predict')[0].body;
    };
    assert.deepEqual([(await walk((i) => i * 7)).grid_moves_off, (await walk((i) => i * 7)).grid_moves], [0, 39]);
    assert.ok((await walk((i) => i * 7.37)).grid_moves_off > 25);
  });
}

test('events dispatched by page scripts are ignored', async () => {
  const sent = await inputFields((b) => {
    for (let i = 0; i < 50; i++) b.fire('pointermove', { ...b.point(i * 9, i), isTrusted: false });
  });
  assert.equal(sent.event_count, 0);
});

test('touches are counted', async () => {
  const b = browser({ reply: allow, window: { ontouchstart: null } });
  init(b, { disableTelemetry: true });
  b.fire('touchstart', { touches: [{ clientX: 5, clientY: 5 }] });
  b.fire('touchend', { changedTouches: [{ clientX: 5, clientY: 5 }] });
  await b.sdk.getToken();
  assert.equal(b.sentTo('/api/predict')[0].body.touch_event_count, 2);
});
