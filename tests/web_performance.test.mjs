import assert from 'node:assert/strict';
import {setImmediate as settle} from 'node:timers/promises';
import test from 'node:test';
import {createUpdates} from '../web/updates.js';

test('polling preserves unchanged text and updates determinate progress, including zero', async t => {
  globalThis.window = new EventTarget();
  globalThis.document = new EventTarget();
  t.after(() => { delete globalThis.window; delete globalThis.document; });
  let poll, meter;
  t.mock.method(globalThis, 'setTimeout', callback => { poll = callback; });

  // Count assignments, including replacement of a text node by identical text.
  const writes = [];
  function el(tag) {
    let text = '', progress;
    const node = {
      append() {}, setAttribute() {},
      toggleAttribute(name, enabled) { this[name] = enabled; },
      hasAttribute(name) { return name === 'value' && progress !== undefined; },
      removeAttribute(name) { if (name === 'value') progress = undefined; },
      get value() { return progress ?? 0; },
      set value(n) { progress = n; writes.push(n); },
      get textContent() { return text; },
      set textContent(value) { text = value; writes.push(value); }
    };
    if (tag === 'progress') meter = node;
    return node;
  }

  const status = {phase: 'downloading', busy: true, done: 0, total: 0};
  const updates = createUpdates({
    api: async () => ({...status}), el, button: el, settingsSection: el, sizeText: String
  });
  updates.sync({game: {gameExe: 'game', launcherExe: 'launcher'}});
  await settle();
  updates.panel();
  assert.equal(meter.hasAttribute('value'), false);
  status.total = 100;
  await poll();
  assert.equal(meter.hasAttribute('value'), true);
  assert.equal(meter.value, 0);
  assert.equal(meter.max, 100);

  writes.length = 0;
  await poll();
  assert.deepEqual(writes, []);
  status.done = 75;
  await poll();
  assert.equal(meter.value, 75);
  assert.ok(writes.some(value => String(value).includes('75%')));
});
