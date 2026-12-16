import assert from 'node:assert/strict';
import {setImmediate as settle} from 'node:timers/promises';
import test from 'node:test';
import {createUpdates} from '../web/updates.js';

const game = {gameExe: 'game', launcherExe: 'launcher', version: '1.0.0.1'};
const current = {current: game.version, released: game.version, phase: 'idle'};
const preload = {...current, kind: 'preload', target: '1.0.0.2', canStart: true};
const live = {...preload, kind: 'update', released: preload.target};

// The service survives page reloads and can have an active worker when a new view connects.
function open(t, cached, catalog, installation = game, offline = false) {
  const host = new EventTarget();
  globalThis.window = Object.assign(new EventTarget(), {chrome: {webview: host}});
  globalThis.document = new EventTarget();
  t.after(() => { delete globalThis.window; delete globalThis.document; });
  const calls = [];
  let poll;
  t.mock.method(globalThis, 'setTimeout', callback => { poll = callback; });
  const service = {status: cached, catalog};
  const updates = createUpdates({
    async api(action) {
      calls.push(action);
      if (action === 'updates.check') service.status = service.catalog;
      return service.status;
    }
  });
  updates.sync({game: installation, offline});
  return {updates, service, calls, poll: () => poll(),
    reopen: () => host.dispatchEvent(new MessageEvent('message', {data: 'window:reopen'}))};
}

test('offline launches only read local status even after reconnecting or reopening', async t => {
  const {updates, calls, reopen} = open(t, current, live, game, true);
  await settle();
  reopen();
  window.dispatchEvent(new Event('online'));
  window.dispatchEvent(new Event('focus'));
  await settle();
  assert.equal(updates.homeStatus(), '离线模式');
  assert.deepEqual(calls, ['updates.status']);
});

test('opening ignores cached check time and coalesces overlapping wake signals', async t => {
  const {updates, calls, service, reopen} = open(t, {...current, checkedAt: Date.now()}, preload);
  await settle();
  assert.deepEqual(calls, ['updates.status', 'updates.check']);
  assert.equal(updates.homeStatus(), '可预下载');
  service.catalog = live;
  reopen();
  window.dispatchEvent(new Event('focus'));
  document.dispatchEvent(new Event('visibilitychange'));
  await settle();
  assert.equal(updates.homeStatus(), '有新版本');
  assert.deepEqual(calls, ['updates.status', 'updates.check', 'updates.check']);
});

test('network recovery retries without a click, ordinary state reads do not', async t => {
  const failed = {phase: 'error', error: 'offline', checkedAt: Date.now()};
  const {updates, calls, service} = open(t, failed, failed);
  await settle();
  updates.sync({game});
  assert.deepEqual(calls, ['updates.status', 'updates.check']);
  service.catalog = live;
  window.dispatchEvent(new Event('online'));
  await settle();
  assert.equal(updates.homeStatus(), '有新版本');
  assert.deepEqual(calls, ['updates.status', 'updates.check', 'updates.check']);
});

test('reopening adopts an ongoing check without starting another one', async t => {
  const {updates, calls, service, poll, reopen} = open(t, {busy: true, phase: 'checking'}, current);
  await settle();
  assert.equal(updates.homeStatus(), '正在检查版本…');
  reopen();
  service.status = preload;
  await poll();
  assert.equal(updates.homeStatus(), '可预下载');
  assert.deepEqual(calls, ['updates.status', 'updates.status']);
});

test('a preload that goes live while downloading becomes installable without auto-installing', async t => {
  const ready = {...live, canStart: false, canInstall: true, phase: 'ready'};
  const {updates, calls, service, poll, reopen} = open(t, {...preload, phase: 'downloading', busy: true}, ready);
  await settle();
  reopen();
  assert.deepEqual(calls, ['updates.status']);
  service.status = {...preload, phase: 'ready', canStart: false};
  await poll();
  await settle();
  assert.equal(updates.homeStatus(), '可安装更新');
  assert.deepEqual(calls, ['updates.status', 'updates.status', 'updates.check']);
});

test('pending recovery takes priority over opening checks', async t => {
  const {updates, calls, reopen} = open(t, {phase: 'recovery'}, live);
  await settle();
  reopen();
  assert.ok(updates.launchLock());
  assert.deepEqual(calls, ['updates.status']);
});

test('locating the launcher triggers a fresh check', async t => {
  const {updates, calls} = open(t, current, live, {...game, launcherExe: ''});
  await settle();
  assert.deepEqual(calls, ['updates.status']);
  updates.sync({game});
  await settle();
  assert.deepEqual(calls, ['updates.status', 'updates.status', 'updates.check']);
});

test('a cached preload is rechecked on opening and when the release becomes available', async t => {
  const ready = {...preload, phase: 'ready', canStart: false, checkedAt: Date.now()};
  let now = ready.checkedAt;
  t.mock.method(Date, 'now', () => now);
  const {updates, calls, service} = open(t, ready, ready);
  await settle();
  service.catalog = {...live, phase: 'ready', canStart: false, canInstall: true};
  now += 120_000;
  updates.sync({game});
  await settle();
  assert.equal(updates.homeStatus(), '可安装更新');
  assert.deepEqual(calls, ['updates.status', 'updates.check', 'updates.check']);
});

test('hidden pages wait for visibility and a changed local build discards stale results', async t => {
  const {updates, calls, service} = open(t, current, current);
  await settle();
  document.hidden = true;
  document.dispatchEvent(new Event('visibilitychange'));
  assert.deepEqual(calls, ['updates.status', 'updates.check']);
  service.catalog = live;
  document.hidden = false;
  document.dispatchEvent(new Event('visibilitychange'));
  await settle();
  assert.equal(updates.homeStatus(), '有新版本');
  service.catalog = {...current, current: live.released, released: live.released};
  updates.sync({game: {...game, version: live.released}});
  await settle();
  assert.equal(updates.homeStatus(), '已是最新版本');
  assert.deepEqual(calls, ['updates.status', 'updates.check', 'updates.check', 'updates.status', 'updates.check']);
});
