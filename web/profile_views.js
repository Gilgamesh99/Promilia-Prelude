import {icon} from './icons.js';

const pages = {
  accounts: {one: '档案', list: '本机档案', add: '新建档案', empty: '还没有账号档案', hint: '用一个名字开始建档，观测、活动和挑战都会归在这里。'},
  observations: {one: '观测', list: '观测履历', add: '记录观测', empty: '还没有观测履历', hint: '记下观测池和获得的物品，或导入已有的观测文件。'},
  events: {one: '活动', list: '活动日志', add: '登记活动', empty: '还没有活动日志', hint: '记下活动日期和参与进度，方便回来接着完成。'},
  dust: {one: '战绩', list: '日渡战绩', add: '登记战绩', empty: '还没有挑战战绩', hint: '按游戏中显示的期数和关卡，留存每一次挑战的成绩。'},
};
const fields = {
  accounts: [
    ['name', '档案名称', 'text', true, '一个便于辨认的名字'], ['region', '区服', 'text', false, '按游戏显示填写'],
    ['uid', '游戏 UID', 'text', false, '导入社区档案时用于核对'], ['note', '备注', 'textarea'],
  ],
  observations: [
    ['pool', '观测池', 'text', true, '游戏中显示的池名'], ['time', '观测时间（北京时间）', 'datetime-local', true],
    ['item', '获得物品', 'text', true, '按游戏显示填写同伴或灵子名称'], ['rarity', '稀有度', 'select'],
    ['count', '已确认次数', 'number', false, '待核时留空'], ['note', '备注', 'textarea'],
  ],
  events: [
    ['title', '活动名称', 'text', true], ['status', '参与进度', 'select'], ['start', '开始日期', 'date'],
    ['end', '结束日期', 'date'], ['note', '进度与备注', 'textarea', false, '记录奖励领取或下次要做的事'],
  ],
  dust: [
    ['period', '期数', 'text', true, '期数名称或轮换日期'], ['stage', '关卡', 'text', true, '关卡或层级名称'],
    ['date', '挑战日期', 'date', true], ['stars', '星数', 'number'], ['score', '成绩', 'number'],
    ['result', '战果', 'text', false, '例如通关或用时'], ['note', '备注', 'textarea'],
  ],
};
const selectors = {
  rarity: [['', '待核'], ['5', '5 星'], ['4', '4 星'], ['3', '3 星'], ['2', '2 星'], ['1', '1 星']],
  status: [['待参与', '待参与'], ['进行中', '进行中'], ['已完成', '已完成']],
};

function el(tag, cls = '', text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}
function group(tag, cls, ...children) {
  const node = el(tag, cls);
  node.append(...children.filter(child => child !== null && child !== undefined));
  return node;
}
function button(text, cls = '', glyph) {
  const node = group('button', 'pr-button ' + cls, glyph ? icon(glyph, 15) : null, el('span', '', text));
  node.type = 'button';
  return node;
}
function select(options, initial) {
  const node = el('select', 'pr-input');
  for (const [value, title] of options) node.add(new Option(title, value));
  if (initial !== undefined && initial !== null) node.value = String(initial);
  return node;
}
function readable(error) { return error?.message || '操作未完成，请重试。'; }
function displayTime(value) { return value ? value.replace('T', ' ') : '时间待核'; }
function beijingNow() { return new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 19); }
function newId() {
  if (globalThis.crypto?.randomUUID) return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('');
}
function accountName(account) { return [account.name, account.region, account.uid && 'UID ' + account.uid].filter(Boolean).join(' · '); }
function accountCounts(account) { return Object.values(account.counts || {}).reduce((total, n) => total + n, 0); }
function tag(text, tone = '') { return el('span', 'pr-tag ' + tone, text); }
function noteText(value, cls, label = '备注') {
  if (!value) return null;
  if (value.length <= 80 && !value.includes('\n')) return el('p', cls, value);
  return group('details', cls + ' pr-long-note', el('summary', '', '查看' + label), el('p', '', value));
}
function emptyState(title, hint, glyph, actions = []) {
  return group('div', 'pr-empty', group('div', 'pr-compass', icon(glyph, 29)), el('h3', '', title),
    el('p', 'pr-muted', hint), group('div', 'pr-actions', ...actions));
}
const numbers = new Intl.NumberFormat('zh-CN');
function metric(label, value, unit, emphasis = false) {
  const text = typeof value === 'number' ? numbers.format(value) : value;
  return group('div', 'pr-metric' + (emphasis ? ' pr-emphasis' : ''), el('dt', '', label),
    group('dd', '', el('strong', value == null ? 'pr-missing' : '', text ?? '未登记'),
      value != null && unit ? el('span', '', unit) : null));
}
// A refreshed row can move or disappear. Keep keyboard users at the same action or a neighbouring record.
function replaceWithFocus(container, children, fallback) {
  const active = document.activeElement;
  const restore = container.contains(active);
  const row = restore && active.closest('[data-record-id]');
  const paging = restore && active.closest('.pr-pagination');
  const neighbour = row && (row.nextElementSibling || row.previousElementSibling);
  const keys = [active?.dataset.prFocus, row && 'edit:' + row.dataset.recordId,
    neighbour && 'edit:' + neighbour.dataset.recordId];
  container.replaceChildren(...children);
  if (!restore) return;
  const controls = [...container.querySelectorAll('[data-pr-focus]:not(:disabled)')].filter(node => !node.closest('[hidden]'));
  const target = keys.filter(Boolean).map(key => controls.find(node => node.dataset.prFocus === key)).find(Boolean)
    || (row && container.querySelector('[data-pr-focus^="edit:"], .pr-empty button'))
    || (paging && container.querySelector('.pr-pagination button:not(:disabled)')) || fallback();
  target?.focus();
}
function dialog(shell, title) {
  const overlay = el('dialog', 'pr-record-dialog');
  const heading = el('h2', '', title);
  heading.id = 'pr-' + newId();
  overlay.setAttribute('aria-labelledby', heading.id);
  const close = button('关闭', 'pr-close');
  const body = el('div', 'pr-dialog-body');
  overlay.append(group('header', 'pr-dialog-head', heading, close), body);
  shell.append(overlay);
  const previous = document.activeElement;
  close.onclick = () => overlay.close();
  overlay.addEventListener('close', () => {
    overlay.remove();
    if (document.activeElement === document.body && shell.isConnected) {
      const replacement = [...shell.querySelectorAll('[data-pr-focus]')].find(node => node.dataset.prFocus === previous?.dataset.prFocus);
      (previous?.isConnected ? previous : replacement)?.focus();
    }
  }, {once: true});
  overlay.addEventListener('cancel', event => {
    if (overlay.getAttribute('aria-busy') === 'true') event.preventDefault();
  });
  overlay.showModal();
  return {overlay, body};
}
function beginSubmission(overlay, submit, message) {
  const label = submit.querySelector('span');
  const original = label.textContent;
  const controls = [...overlay.querySelectorAll('button:enabled,input:enabled,select:enabled,textarea:enabled')].filter(node => node !== submit);
  submit.focus();
  submit.setAttribute('aria-disabled', 'true');
  overlay.setAttribute('aria-busy', 'true');
  label.textContent = message;
  for (const control of controls) control.disabled = true;
  return () => {
    for (const control of controls) control.disabled = false;
    label.textContent = original;
    submit.removeAttribute('aria-disabled');
    overlay.removeAttribute('aria-busy');
  };
}
function formField(config, row) {
  const [key, label, type, required, placeholder] = config;
  const defaults = {date: beijingNow().slice(0, 10), time: beijingNow(), count: 1, status: '待参与'};
  const value = row ? row[key] : defaults[key];
  const node = type === 'select' ? select(selectors[key], value ?? '') : el(type === 'textarea' ? 'textarea' : 'input', 'pr-input');
  if (type !== 'select' && type !== 'textarea') node.type = type;
  if (type !== 'select') node.value = value ?? '';
  if (type === 'number') {
    node.min = key === 'count' ? '1' : '0';
    node.max = key === 'count' ? '1000000' : key === 'stars' && row?.source !== 'yoyo-data' ? '999' : '9007199254740991';
    node.step = '1';
  }
  if (type === 'datetime-local') node.step = '1';
  if (type === 'textarea') { node.rows = 3; node.maxLength = 2000; }
  if (key === 'uid') { node.inputMode = 'numeric'; node.pattern = '[0-9]{1,24}'; node.maxLength = 24; }
  if (key === 'name') node.maxLength = 64;
  if (key === 'region') node.maxLength = 48;
  node.name = key;
  if (placeholder) node.placeholder = placeholder;
  node.required = Boolean(required) && !(row?.source && (key === 'time' || key === 'date'));
  if (row?.source === 'yoyo-data' && ['period', 'stage', 'date', 'stars'].includes(key)) node.readOnly = true;
  const caption = el('span', 'pr-label', row?.source === 'yoyo-data' && key === 'date' ? '观测日期' : label);
  if (node.required) caption.append(el('b', 'pr-mark', ' *'));
  return group('label', 'pr-field' + (type === 'textarea' ? ' pr-wide' : ''), caption, node);
}

function compactCommunity(document, page) {
  // Forward only the public fields used by this page.
  const isArray = Array.isArray;
  if (!isArray(document.characters) || !isArray(document.items) || !isArray(document.gacha)) {
    throw new Error('星原档案室文件缺少必需数组。');
  }
  const base = {format: document.format, schema_version: document.schema_version, account: {uid: document.account?.uid},
    characters: [], items: [], gacha: []};
  if (page === 'observations') {
    const keys = ['pool_id', 'record_id', 'reward_index', 'gacha_time_raw', 'item_type', 'item_id'];
    base.gacha = document.gacha.map((row, index) => {
      if (!row || typeof row !== 'object' || isArray(row)) throw new Error('第 ' + (index + 1) + ' 条观测记录格式无效。');
      return Object.fromEntries(keys.filter(key => Object.hasOwn(row, key)).map(key => [key, row[key]]));
    });
  } else if (page === 'dust' && Object.hasOwn(document, 'promilia')) {
    function pick(row, keys, label) {
      if (!row || typeof row !== 'object' || isArray(row)) throw new Error(label + ' 须为对象。');
      return Object.fromEntries(keys.filter(key => Object.hasOwn(row, key)).map(key => [key, row[key]]));
    }
    const extension = document.promilia;
    const part = pick(extension, ['schema_version', 'export_revision'], 'promilia');
    for (const key of ['shops', 'inventory', 'currencies', 'handbook']) {
      if (!isArray(extension[key])) throw new Error('扩展文件缺少 ' + key + ' 数组。');
      part[key] = [];
    }
    part.coverage = pick(extension.coverage, [], 'coverage');
    if (Object.hasOwn(extension.coverage, 'abyss')) {
      part.coverage.abyss = pick(extension.coverage.abyss, ['status', 'observedAt'], 'coverage.abyss');
    }
    if (part.coverage.abyss?.status !== 'unobserved' && Object.hasOwn(extension, 'abyss')) {
      const raw = extension.abyss;
      part.abyss = pick(raw, ['rotation_id', 'rotation_mode_end_time'], 'abyss');
      if (raw.overview != null) part.abyss.overview = pick(raw.overview, ['total_star'], 'overview');
      if (Object.hasOwn(raw, 'rotation_mode_info')) {
        if (!isArray(raw.rotation_mode_info)) throw new Error('轮换明细须为数组。');
        part.abyss.rotation_mode_info = raw.rotation_mode_info.map(row => pick(row, ['star_num'], '轮换明细'));
      }
    }
    base.promilia = part;
  }
  return base;
}

function drawRange(minimum, maximum) {
  if (minimum == null && maximum == null) return '待核';
  if (maximum == null) return '≥' + numbers.format(minimum);
  if (minimum == null) return '≤' + numbers.format(maximum);
  return minimum === maximum ? numbers.format(minimum) : numbers.format(minimum) + '–' + numbers.format(maximum);
}

// Both the daily and per-pool charts use the same scale for the known and possible portions.
function rangeTrack(low, high, scale) {
  const track = el('span', 'pr-range-track');
  track.setAttribute('aria-hidden', 'true');
  track.style.setProperty('--known', ((low ?? 0) / scale * 100) + '%');
  track.style.setProperty('--possible', (high != null ? (high - (low ?? 0)) / scale * 100 : 0) + '%');
  return track;
}
function rangeLegend(points) {
  const bounded = points.some(p => p.drawsMax != null && p.drawsMax !== p.drawsMin);
  const unbounded = points.some(p => p.drawsMax == null && p.drawsMin != null);
  return group('div', 'pr-legend', el('span', 'pr-key-known', bounded || unbounded ? '已登记下限' : '已登记抽数'),
    bounded ? el('span', 'pr-key-possible', '可能增加的抽数') : null,
    unbounded ? el('span', '', '≥ 表示上限待核') : null);
}
function chart(stats) {
  const trend = stats.trend;
  const figure = group('section', 'pr-chart', group('div', 'pr-chart-head', el('h3', '', '七日观测趋势'),
    stats.latest ? el('span', 'pr-muted', '截至 ' + stats.latest) : null));
  if (trend.some(p => p.drawsMin > 0 || p.drawsMax > 0)) {
    const scale = Math.max(1, ...trend.map(p => p.drawsMax ?? p.drawsMin ?? 0));
    const bars = el('ol', 'pr-bars');
    for (const point of trend) {
      const count = drawRange(point.drawsMin, point.drawsMax);
      const date = el('time', 'pr-bar-date', point.date.slice(5));
      date.dateTime = point.date;
      const column = group('li', 'pr-bar', el('b', 'pr-bar-count', count), rangeTrack(point.drawsMin, point.drawsMax, scale), date);
      column.title = point.date + '，已登记 ' + count + ' 抽';
      bars.append(column);
    }
    figure.append(bars, rangeLegend(trend));
  } else {
    figure.append(el('p', 'pr-chart-empty', stats.latest ? '这七日没有可按日期统计的观测。' : '还没有日期可核对的观测。'));
  }
  if (stats.undatedBatches) figure.append(el('p', 'pr-muted pr-chart-note', stats.undatedBatches + ' 批日期待核，已计入总览。'));
  return figure;
}

// Keep one set of headings for desktop columns and their labels in a narrow window.
function recordTable(label, headers, body) {
  const head = el('tr');
  for (const title of headers) {
    const cell = el('th', '', title);
    cell.scope = 'col';
    head.append(cell);
  }
  for (const row of body.rows) {
    for (const cell of row.cells) cell.dataset.label = headers[cell.cellIndex];
  }
  const table = group('table', 'pr-table', group('thead', '', head), body);
  table.setAttribute('aria-label', label);
  return table;
}

function poolHistory(analysis) {
  const body = el('tbody');
  const scale = analysis.pools.reduce((largest, p) => Math.max(largest, p.drawsMax ?? p.drawsMin ?? 0), 1);
  for (const pool of analysis.pools) {
    const identity = [pool.poolType, pool.poolId && '池号 ' + pool.poolId].filter(Boolean).join(' · ');
    const name = group('td', '', el('b', '', pool.pool), identity ? el('small', 'pr-pool-type', identity) : null);
    if (pool.note && pool.note !== analysis.note) {
      name.append(group('details', 'pr-pool-detail', el('summary', '', '计算依据'), el('p', '', pool.note)));
    }
    const draws = group('div', 'pr-pool-draws', el('b', '', drawRange(pool.drawsMin, pool.drawsMax)), rangeTrack(pool.drawsMin, pool.drawsMax, scale));
    const since = pool.goldCount ? drawRange(pool.sinceGoldMin, pool.sinceGoldMax) : '尚无五星记录';
    body.append(group('tr', '', name, group('td', '', draws), el('td', '', numbers.format(pool.goldCount)),
      el('td', '', since), el('td', '', pool.goldCount ? displayTime(pool.lastGoldTime) : '—')));
  }
  const headers = ['观测池', '已登记抽数', '五星条目', '距最近五星（抽）', '最近五星时间（北京）'];
  return group('section', 'pr-pool-history', group('div', 'pr-history-head', el('h3', '', '各池五星履历'), rangeLegend(analysis.pools)),
    recordTable('各池五星履历', headers, body), analysis.note ? el('p', 'pr-muted pr-pool-note', analysis.note) : null);
}

export async function renderRecords(host, page, api, context = {}) {
  const config = pages[page];
  if (!config) throw new Error('未知的记录页面。');
  const shell = el('div', 'pr-records pr-' + page);
  const content = el('div', 'pr-content');
  const loading = el('p', 'pr-muted', '正在读取本地档案…');
  loading.setAttribute('role', 'status');
  content.append(loading);
  shell.append(content);
  host.replaceChildren(shell);
  const attached = host.isConnected;
  const live = () => host.contains(shell) && (!attached || shell.isConnected);
  let accounts = [], owner = null, generation = 0;
  let query = '', pool = '', currentPage = 1, currentView = 'records';
  const notify = (message, type) => context.notify?.(message, type);
  const confirmAction = message => {
    if (context.confirm) return context.confirm(message);
    const {overlay, body} = dialog(shell, '确认删除');
    const cancel = button('取消');
    const remove = button('确认删除', 'pr-danger');
    cancel.onclick = () => overlay.close('cancel');
    remove.onclick = () => overlay.close('delete');
    body.append(el('p', '', message), group('div', 'pr-form-foot', cancel, remove));
    cancel.focus();
    return new Promise(resolve => overlay.addEventListener('close', () => resolve(overlay.returnValue === 'delete'), {once: true}));
  };

  function action(text, cls, glyph, callback, focusKey = text) {
    const node = button(text, cls, glyph);
    node.dataset.prFocus = focusKey;
    node.addEventListener('click', async () => {
      if (node.disabled || node.getAttribute('aria-busy') === 'true') return;
      node.setAttribute('aria-busy', 'true');
      try { await callback(); }
      catch (error) { if (live()) notify(readable(error), 'error'); }
      finally { node.removeAttribute('aria-busy'); }
    });
    return node;
  }
  async function refresh(global = false) {
    if (global && context.refresh) {
      try { await context.refresh(); }
      catch (error) { if (live()) notify(readable(error), 'error'); }
    }
    if (live()) await load();
  }
  async function switchTo(id) {
    if (content.inert) return;
    const trigger = document.activeElement;
    const restore = content.contains(trigger);
    const switching = el('p', 'pr-muted pr-switching', '正在切换档案…');
    switching.setAttribute('role', 'status');
    shell.prepend(switching);
    content.hidden = true;
    content.inert = true;
    content.setAttribute('aria-busy', 'true');
    try {
      await api('accounts.switch', {id});
      generation++;
      query = ''; pool = ''; currentPage = 1;
      await refresh(true);
    } finally {
      switching.remove();
      content.hidden = false;
      content.inert = false;
      content.removeAttribute('aria-busy');
      if (restore && live() && document.activeElement === document.body) {
        const key = page === 'accounts' ? 'edit:' + id : 'account-picker';
        const replacement = [...content.querySelectorAll('[data-pr-focus]')].find(node => node.dataset.prFocus === key);
        (trigger.isConnected ? trigger : replacement || content.querySelector('.pr-empty button'))?.focus();
      }
    }
  }
  function makeEditor(row = null) {
    const current = owner;
    const draftId = row?.id || newId();
    const {overlay, body} = dialog(shell, row ? '编辑' + config.one : config.add);
    const form = el('form', 'pr-form');
    const grid = el('div', 'pr-form-grid');
    if (page !== 'accounts') form.append(el('p', 'pr-form-context', '所属档案　' + accountName(current)));
    for (const field of fields[page]) grid.append(formField(field, row));
    form.append(grid);
    if (row?.source && page === 'observations') {
      const source = row.source;
      form.append(el('p', 'pr-form-context', '星原档案室 · 池 ' + source.pool_id + ' / 记录 ' + source.record_id + ' / 奖励序号 ' + source.reward_index));
    }
    if (row?.source && page === 'dust') {
      form.append(el('p', 'pr-form-context', '来源快照 · 明确总星 ' + (row.total_stars ?? '待核') + ' / 已观测星 ' + (row.observed_stars ?? '待核')));
    }
    const error = el('p', 'pr-error');
    error.setAttribute('role', 'alert');
    const submit = button(row ? '保存修改' : '保存' + config.one, 'pr-primary', 'check');
    submit.type = 'submit';
    const cancel = button('取消');
    cancel.onclick = () => overlay.close();
    form.append(error, group('div', 'pr-form-foot', cancel, submit));
    body.append(form);
    const initial = Object.fromEntries(new FormData(form));
    form.querySelector('input:not([readonly]),select,textarea')?.focus();
    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (overlay.getAttribute('aria-busy') === 'true') return;
      const entries = [...new FormData(form)];
      const values = Object.fromEntries(row ? entries.filter(([key, value]) => initial[key] !== value) : entries);
      const finish = beginSubmission(overlay, submit, '正在保存…');
      error.textContent = '';
      try {
        if (page === 'accounts') await api('accounts.' + (row ? 'update' : 'create'), {...values, id: draftId});
        else await api('records.' + (row ? 'update' : 'create'), {kind: page, accountId: current.id, id: draftId,
          record: row ? values : {...values, id: draftId}});
        if (!live()) return;
        overlay.close();
        notify(config.one + '已保存');
        await refresh(page === 'accounts');
      } catch (problem) { error.textContent = readable(problem); }
      finally { finish(); }
    });
  }
  async function remove(row) {
    const selected = owner;
    if (page === 'accounts') {
      const preview = await api('accounts.deletePreview', {id: row.id});
      if (!live()) return;
      const message = '删除「' + preview.name + '」及其 ' + preview.count + ' 条关联记录？此操作无法撤销。';
      if (!await confirmAction(message) || !live()) return;
      await api('accounts.delete', {id: row.id, confirmation: preview.token});
    } else {
      const title = row.item || row.title || row.stage;
      if (!await confirmAction('删除「' + title + '」这条' + config.one + '记录？') || !live()) return;
      await api('records.delete', {kind: page, accountId: selected.id, id: row.id});
    }
    if (!live()) return;
    notify(config.one + '已删除');
    await refresh(page === 'accounts');
  }
  async function exportFile() {
    const packet = page === 'accounts' ? await api('accounts.export') : await api('records.export', {accountId: owner.id, kind: page});
    const name = '星原序曲-' + config.list + '-' + beijingNow().slice(0, 10) + '.json';
    const content = JSON.stringify(packet, null, 2);
    try {
      const result = await api('file.export', {name, content});
      if (result?.saved) notify('文件已导出');
    } catch (error) {
      if (!/unknown|unsupported|不支持|没有这项操作|未知的操作/i.test(readable(error))) throw error;
      const url = URL.createObjectURL(new Blob([content], {type: 'application/json'}));
      const link = el('a');
      link.href = url; link.download = name;
      document.body.append(link); link.click(); link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
      notify('已开始下载');
    }
  }
  function makeImporter() {
    const current = owner;
    const {overlay, body} = dialog(shell, '导入' + config.one);
    const file = el('input', 'pr-input pr-file');
    file.type = 'file'; file.accept = '.json,application/json';
    const status = el('p', 'pr-import-preview', '请选择 UTF-8 编码的 JSON 文件。');
    status.setAttribute('role', 'status');
    const help = page === 'accounts' ? '合并档案及关联记录。重复记录保留本机修改。' :
      page === 'events' ? '支持本应用导出的活动文件。' : '支持本应用导出的文件，以及星原档案室 data.json（yoyo-data v1）。';
    const error = el('p', 'pr-error');
    error.setAttribute('role', 'alert');
    const cancel = button('取消');
    cancel.onclick = () => overlay.close();
    const submit = button('确认导入', 'pr-primary', 'upload');
    submit.disabled = true;
    const fileLabel = group('label', 'pr-field', el('span', 'pr-label', '记录文件'), file);
    body.append(el('p', 'pr-form-context', page === 'accounts' ? '目的地　本机档案库' : '目标档案　' + accountName(current)),
      fileLabel, el('p', 'pr-muted', help), status, error, group('div', 'pr-form-foot', cancel, submit));
    let doc = null, parseId = 0, bindUid = false;
    file.onchange = async () => {
      const attempt = ++parseId;
      const chosen = file.files[0];
      doc = null; bindUid = false; error.textContent = ''; submit.disabled = true;
      if (!chosen) { status.textContent = '请选择文件。'; return; }
      status.textContent = '正在读取文件…';
      try {
        if (chosen.size > 64 * 1024 * 1024) throw new Error('文件超过 64 MiB，请选择较小的记录文件。');
        const text = new TextDecoder('utf-8', {fatal: true}).decode(await chosen.arrayBuffer());
        let data;
        try { data = JSON.parse(text); } catch { throw new Error('JSON 格式无效，请检查文件内容。'); }
        if (!data || typeof data !== 'object' || Array.isArray(data)) throw new Error('文件须包含版本化的记录对象。');
        let brief;
        if (page === 'accounts') {
          if (data.format !== 'promilia-prelude/accounts' || data.version !== 1 || !Array.isArray(data.accounts)) throw new Error('请选择本应用导出的账号档案 JSON。');
          brief = '将合并 ' + data.accounts.length + ' 个档案及其关联记录。';
        } else if (data.format === 'yoyo-data' && (page === 'observations' || page === 'dust')) {
          data = compactCommunity(data, page);
          if (data.schema_version !== 1) throw new Error('目前支持 yoyo-data 版本 1。');
          brief = page === 'observations' ? '含 ' + data.gacha.length + ' 条观测明细。' : '将导入文件中已观测的日渡尘影成绩。';
        } else {
          if (data.format !== 'promilia-prelude/records' || data.version !== 1 || data.kind !== page || !Array.isArray(data.records)) throw new Error('文件格式或记录类型与当前页面不符。');
          brief = '含 ' + data.records.length + ' 条记录。';
        }
        const uid = data.account?.uid == null ? '' : String(data.account.uid);
        if (uid && current?.uid && uid.replace(/^0+/, '') !== current.uid.replace(/^0+/, '')) throw new Error('文件 UID 与目标档案不符，请切换账号。');
        if (attempt !== parseId) return;
        bindUid = Boolean(page !== 'accounts' && uid && !current.uid);
        status.textContent = chosen.name + ' · ' + brief + (bindUid ? ' 确认后将绑定 UID ' + uid + '。' : '');
        doc = data; submit.disabled = false;
      } catch (problem) {
        if (attempt === parseId) { status.textContent = ''; error.textContent = readable(problem); }
      }
    };
    submit.onclick = async () => {
      if (!doc || submit.disabled || overlay.getAttribute('aria-busy') === 'true') return;
      const finish = beginSubmission(overlay, submit, '正在导入…');
      error.textContent = '';
      try {
        const result = page === 'accounts' ? await api('accounts.import', {document: doc}) :
          await api('records.import', {accountId: current.id, kind: page, document: doc, bindUid});
        if (!live()) return;
        query = ''; pool = ''; currentPage = 1; currentView = 'records';
        await refresh(page === 'accounts' || bindUid);
        if (!live()) return;
        overlay.close();
        if (page !== 'accounts') content.querySelector('[data-pr-focus="view-records"], .pr-empty button')?.focus();
        const unit = page === 'accounts' ? ' 个档案' : ' 条记录';
        const extra = page === 'accounts' ? '，新增关联记录 ' + result.recordsInserted + ' 条' : '';
        notify('新增 ' + result.inserted + unit + '，已有 ' + result.skipped + unit + extra);
      } catch (problem) { error.textContent = readable(problem); }
      finally { finish(); }
    };
    file.focus();
  }

  function toolsBar(showAdd = true) {
    return group('div', 'pr-actions', showAdd ? action(config.add, 'pr-primary', null, makeEditor) : null,
      action('导入', 'pr-transfer', 'upload', makeImporter), action('导出', 'pr-transfer', 'download', exportFile));
  }
  function accountPicker() {
    const picker = select(accounts.map(a => [a.id, accountName(a)]), owner.id);
    picker.dataset.prFocus = 'account-picker';
    picker.onchange = async () => {
      try { await switchTo(picker.value); }
      catch (error) { picker.value = owner.id; if (live()) notify(readable(error), 'error'); }
    };
    return group('label', 'pr-picker', el('span', '', '当前档案'), picker);
  }
  function accountRow(account) {
    const selected = account.id === owner?.id;
    const actions = group('div', 'pr-card-actions', action('编辑', 'pr-link', null, () => makeEditor(account), 'edit:' + account.id),
      action('删除', 'pr-link pr-danger', null, () => remove(account), 'delete:' + account.id));
    if (!selected) actions.prepend(action('切换至此档案', 'pr-switch', null, () => switchTo(account.id), 'switch:' + account.id));
    const counts = el('dl', 'pr-account-counts');
    for (const [key, label] of [['observations', '观测'], ['events', '活动'], ['dust', '战绩']]) {
      counts.append(group('div', '', el('dt', '', label), el('dd', '', numbers.format(account.counts[key]))));
    }
    const info = group('div', 'pr-account-info', group('div', 'pr-account-title', el('h2', '', account.name), selected ? el('span', 'pr-current-label', '当前档案') : null),
      el('p', 'pr-account-id', [account.region, account.uid && 'UID ' + account.uid].filter(Boolean).join(' · ') || '本地档案'),
      noteText(account.note, 'pr-note'));
    const row = group('article', 'pr-account-row' + (selected ? ' pr-current' : ''), info, counts, actions);
    row.dataset.recordId = account.id;
    return row;
  }
  function accountsPage() {
    if (!accounts.length) {
      return emptyState(config.empty, config.hint, 'accounts', [action(config.add, 'pr-primary', null, makeEditor), action('导入档案', '', 'upload', makeImporter, '导入')]);
    }
    const regions = new Set(accounts.map(a => a.region).filter(Boolean)).size;
    const count = accounts.reduce((n, a) => n + accountCounts(a), 0);
    const summary = group('p', 'pr-account-summary', el('strong', '', numbers.format(accounts.length) + ' 个档案'),
      el('span', '', '已记录 ' + numbers.format(regions) + ' 个区服'), el('span', '', '共 ' + numbers.format(count) + ' 条记录'));
    const ordered = owner ? [owner, ...accounts.filter(account => account.id !== owner.id)] : accounts;
    return group('div', 'pr-ledger', group('header', 'pr-toolbar', summary, toolsBar()), group('div', 'pr-account-list', ...ordered.map(accountRow)));
  }
  function metricsPanel(stats) {
    if (page === 'events') return group('dl', 'pr-metrics', metric('登记活动', stats.total, '个', true),
      metric('进行中', stats.statuses['进行中'] || 0, '个'), metric('已完成', stats.statuses['已完成'] || 0, '个'));
    if (page === 'dust') return group('dl', 'pr-metrics', metric('挑战履历', stats.total, '条', true),
      metric('记录期数', stats.periods, '期'), metric('最高记录分', stats.bestScore, '分'));
    return group('dl', 'pr-metrics', metric('已登记观测', drawRange(stats.drawsMin, stats.drawsMax), '抽', true),
      metric('观测池', stats.analysis.pools.length, '个'), metric('五星条目', stats.analysis.pools.reduce((n, p) => n + p.goldCount, 0), '条'));
  }
  function observationAnalysis(stats) {
    const grades = Object.entries(stats.rarities).sort(([a], [b]) => (Number(b) || 0) - (Number(a) || 0));
    const distribution = el('ul', 'pr-distribution');
    for (const [rarity, count] of grades) {
      const fill = el('span', 'pr-dist-fill');
      fill.style.width = (count / stats.total * 100) + '%';
      const track = group('span', 'pr-dist-track', fill);
      track.setAttribute('aria-hidden', 'true');
      distribution.append(group('li', 'pr-dist-row' + (rarity === '5' ? ' pr-five' : rarity === 'unknown' ? ' pr-unknown' : ''),
        el('span', '', rarity === 'unknown' ? '待核' : rarity + ' 星'), track, el('b', '', numbers.format(count) + ' 条')));
    }
    return group('div', 'pr-analysis', chart(stats), group('section', 'pr-rarities',
      group('div', 'pr-chart-head', el('h3', '', '稀有度分布'), el('span', 'pr-muted', '共 ' + numbers.format(stats.total) + ' 条履历')), distribution));
  }
  function filterForm(data, apply) {
    const form = el('form', 'pr-filter');
    const search = el('input', 'pr-input');
    search.type = 'search'; search.value = query; search.maxLength = 120;
    search.placeholder = {observations: '搜索物品、观测池或备注', events: '搜索活动、进度或备注', dust: '搜索期数、关卡或战果'}[page];
    search.setAttribute('aria-label', search.placeholder);
    search.dataset.prFocus = 'search';
    form.append(group('label', 'pr-search', icon('search', 16), search));
    let poolSelect = null;
    if (page === 'observations' && (data.stats.pools.length || pool)) {
      const options = [...new Set([...data.stats.pools, ...(pool ? [pool] : [])])];
      poolSelect = select([['', '全部观测池'], ...options.map(s => [s, s])], pool);
      poolSelect.setAttribute('aria-label', '筛选观测池');
      poolSelect.dataset.prFocus = 'pool';
      form.append(poolSelect);
      poolSelect.onchange = () => form.requestSubmit();
    }
    const submit = button('筛选', 'pr-small');
    submit.type = 'submit'; submit.dataset.prFocus = 'filter';
    const reset = () => {
      search.value = '';
      if (poolSelect) poolSelect.value = '';
      search.focus();
      return apply('', '', 1);
    };
    const clear = action('清除', 'pr-link', null, reset);
    form.append(submit, clear);
    form.onsubmit = event => {
      event.preventDefault();
      apply(search.value.trim(), poolSelect?.value || '', 1);
    };
    return {form, search, poolSelect, clear, reset};
  }
  function cells(row) {
    const main = (title, sub, label) => group('div', 'pr-cell-main', el('b', '', title), noteText(sub, 'pr-muted', label));
    if (page === 'observations') return [main(row.item, row.source ? '星原档案室 · 奖励序号 ' + row.source.reward_index : row.note),
      row.pool, displayTime(row.time), tag(row.rarity ? row.rarity + ' 星' : '待核', row.rarity === 5 ? 'pr-gilt' : ''), row.count ?? '待核'];
    if (page === 'events') return [main(row.title, row.note), tag(row.status, row.status === '已完成' ? 'pr-positive' : ''), row.start || '未填写', row.end || '未填写'];
    let stars = row.stars == null ? '未填写' : row.stars + ' 星';
    if (row.source === 'yoyo-data') stars = '总星 ' + (row.total_stars ?? '待核') + ' · 已观测 ' + (row.observed_stars ?? '待核');
    return [main(row.stage, row.note), row.period, stars, main(row.score ?? '未填写', row.result, '战果'), row.date || '日期待核'];
  }
  function table(data) {
    const headers = {observations: ['获得物品', '观测池', '观测时间（北京）', '稀有度', '已确认次数'],
      events: ['活动', '进度', '开始日期', '结束日期'], dust: ['关卡', '期数', '星数', '成绩与战果', '挑战／观测日期']}[page];
    const tbody = el('tbody');
    for (const row of data.records) {
      const tr = el('tr');
      tr.dataset.recordId = row.id;
      for (const cell of cells(row)) {
        const td = el('td');
        if (cell instanceof Node) td.append(cell); else td.textContent = String(cell);
        tr.append(td);
      }
      tr.append(group('td', '', group('div', 'pr-row-actions', action('编辑', 'pr-link', null, () => makeEditor(row), 'edit:' + row.id),
        action('删除', 'pr-link pr-danger', null, () => remove(row), 'delete:' + row.id))));
      tbody.append(tr);
    }
    const result = recordTable(config.list, [...headers, '操作'], tbody);
    const dateColumn = page === 'dust' ? 4 : 2;
    result.tHead.rows[0].cells[dateColumn].setAttribute('aria-sort', 'descending');
    return result;
  }
  function recordViews(history, total, stats) {
    const list = el('div', 'pr-view-tabs');
    list.setAttribute('role', 'tablist');
    list.setAttribute('aria-label', config.list + '视图');
    const scope = el('span', 'pr-total');
    const analysis = el('section', 'pr-stats');
    analysis.tabIndex = 0;
    const prefix = 'pr-' + page;
    const views = [['records', '记录明细', history], ['analysis', '统计分析', analysis]];
    const tabs = views.map(([key, label, panel]) => {
      const tab = button(label, 'pr-view-tab');
      tab.id = prefix + '-' + key;
      tab.dataset.prFocus = 'view-' + key;
      tab.setAttribute('role', 'tab');
      panel.id = tab.id + '-panel';
      tab.setAttribute('aria-controls', panel.id);
      panel.setAttribute('role', 'tabpanel');
      panel.setAttribute('aria-labelledby', tab.id);
      tab.onclick = () => activate(key);
      list.append(tab);
      return tab;
    });
    list.onkeydown = event => {
      const index = tabs.indexOf(event.target);
      if (index < 0) return;
      const next = {ArrowLeft: (index + tabs.length - 1) % tabs.length, ArrowRight: (index + 1) % tabs.length,
        Home: 0, End: tabs.length - 1}[event.key];
      if (next === undefined) return;
      event.preventDefault();
      activate(views[next][0]);
      tabs[next].focus();
    };
    function showAnalysis() {
      if (analysis.childElementCount) return;
      analysis.append(metricsPanel(stats));
      if (page === 'observations') analysis.append(observationAnalysis(stats), poolHistory(stats.analysis));
    }
    function activate(key) {
      currentView = key;
      views.forEach(([name, , panel], i) => {
        const selected = name === key;
        panel.hidden = !selected;
        tabs[i].tabIndex = selected ? 0 : -1;
        tabs[i].setAttribute('aria-selected', String(selected));
      });
      total.hidden = key !== 'records';
      scope.hidden = key !== 'analysis';
      if (key === 'analysis') showAnalysis();
    }
    function updateStats(next) {
      scope.textContent = '全档案 · ' + numbers.format(next.total) + ' 条记录';
      // A pending filter can finish while someone is reading an open calculation note.
      if (analysis.childElementCount && (stats === next || JSON.stringify(stats) === JSON.stringify(next))) return;
      stats = next;
      analysis.replaceChildren();
      if (currentView === 'analysis') showAnalysis();
    }
    activate(currentView);
    return {bar: group('div', 'pr-view-bar', list, total, scope), analysis, updateStats};
  }
  function pagination(response, go) {
    const prev = action('上一页', 'pr-small', null, () => go(response.page - 1));
    const next = action('下一页', 'pr-small', null, () => go(response.page + 1));
    prev.disabled = response.page === 1;
    next.disabled = response.page === response.pages;
    const input = el('input', 'pr-input');
    input.type = 'number'; input.min = '1'; input.max = String(response.pages); input.required = true;
    input.value = String(response.page); input.setAttribute('aria-label', '页码'); input.dataset.prFocus = 'page-number';
    const jump = button('跳转', 'pr-small');
    jump.type = 'submit'; jump.dataset.prFocus = 'page-jump';
    const form = group('form', 'pr-pagination', prev, group('label', 'pr-page-number', el('span', '', '第'), input,
      el('span', '', '/ ' + numbers.format(response.pages) + ' 页')), jump, next);
    form.setAttribute('aria-label', '记录分页');
    form.onsubmit = event => { event.preventDefault(); go(input.valueAsNumber); };
    return form;
  }
  function recordsPage(data) {
    const toolbar = group('header', 'pr-toolbar', accountPicker(), toolsBar(Boolean(data.stats.total)));
    const area = group('div', 'pr-ledger', toolbar);
    const panel = el('section', 'pr-history');
    if (!data.stats.total) {
      query = ''; pool = ''; currentView = 'records';
      panel.append(emptyState(config.empty, config.hint, page, [action(config.add, 'pr-primary', null, makeEditor, 'empty:add')]));
      area.append(panel);
      return area;
    }
    const total = el('span', 'pr-total');
    total.setAttribute('role', 'status');
    const views = recordViews(panel, total, data.stats);
    area.append(views.bar, panel, views.analysis);
    const version = generation;
    const accountId = owner.id;
    const result = el('div', 'pr-results');
    const filters = filterForm(data, apply);
    let latest = 0, pending = '';
    panel.append(filters.form, result);
    update(data);
    return area;

    function update(response) {
      const filtered = Boolean(query || pool);
      total.textContent = filtered ? '匹配 ' + numbers.format(response.total) + ' 条 / 共 ' + numbers.format(response.stats.total) + ' 条' : '共 ' + numbers.format(response.total) + ' 条记录';
      views.updateStats(response.stats);
      filters.clear.hidden = !filtered || !response.total;
      const children = [response.records.length ? table(response) : emptyState('没有匹配的记录', '可更换关键词或查看全部记录。', 'search',
        [action('清除筛选', '', null, filters.reset)])];
      if (response.pages > 1) {
        children.unshift(pagination(response, pageNumber => apply(query, pool, pageNumber)));
      }
      replaceWithFocus(result, children, () => filters.search);
    }
    async function apply(term, selectedPool, nextPage) {
      const key = JSON.stringify([term, selectedPool, nextPage]);
      if (version !== generation || !live() || pending === key) return;
      const request = ++latest;
      pending = key;
      result.setAttribute('aria-busy', 'true');
      const current = () => request === latest && version === generation && live();
      try {
        const response = await api('records.list', {kind: page, accountId, query: term, pool: selectedPool, page: nextPage});
        if (!current()) return;
        const turnPage = currentPage !== response.page && result.getBoundingClientRect().top < 0;
        query = term; pool = selectedPool; currentPage = response.page;
        if (!response.stats.total) await load();
        else {
          update(response);
          if (turnPage && currentView === 'records' && result.contains(document.activeElement)) result.scrollIntoView({block: 'start'});
        }
      } catch (error) {
        if (current()) {
          if (filters.poolSelect) filters.poolSelect.value = pool;
          notify(readable(error), 'error');
        }
      } finally {
        if (request === latest) { pending = ''; result.removeAttribute('aria-busy'); }
      }
    }
  }
  async function load() {
    const version = ++generation;
    content.setAttribute('aria-busy', 'true');
    try {
      const accountData = await api('accounts.list', {});
      if (!live() || version !== generation) return;
      accounts = accountData.accounts;
      owner = accounts.find(a => a.id === accountData.activeId) || null;
      let result;
      if (page === 'accounts') result = accountsPage();
      else if (!owner) result = emptyState('先建立一份账号档案', '每个档案分别保存观测、活动和日渡战绩。', page,
        [action('前往账号档案', 'pr-primary', 'accounts', () => context.navigate?.('accounts'))]);
      else {
        const data = await api('records.list', {kind: page, accountId: owner.id, query, pool, page: currentPage});
        if (!live() || version !== generation) return;
        currentPage = data.page;
        result = recordsPage(data);
      }
      replaceWithFocus(content, [result], () => content.querySelector('.pr-primary, .pr-empty button'));
    } catch (error) {
      if (live() && version === generation) replaceWithFocus(content, [emptyState('记录读取失败', readable(error), 'warning',
        [action('重试', '', 'refresh', load)])], () => content.querySelector('.pr-empty button'));
    } finally { if (version === generation) content.removeAttribute('aria-busy'); }
  }
  await load();
}
