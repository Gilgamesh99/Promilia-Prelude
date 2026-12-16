import { icon } from './icons.js';
import { createToolPage } from './tool_page.js';
import { renderRecords } from './profile_views.js';
import { createCommands } from './commands.js';
import { createBackgrounds, showDialog } from './backgrounds.js';
import { createUpdates } from './updates.js';

const pages = {
  home: ['首页', '启程大厅'], news: ['新闻', '官方新闻'], shots: ['截图', '截图库'],
  tools: ['工具', '工具与攻略'], settings: ['资源与设置', '资源与设置'], accounts: ['账号', '账号'],
  observations: ['观测', '观测'], events: ['活动', '活动'], dust: ['日渡尘影', '日渡尘影']
};
const pathFields = [
  { key: 'gameDir', target: 'game', name: '游戏目录', icon: 'game' },
  { key: 'launcherDir', target: 'launcher', name: '官方启动器目录', icon: 'launcher' },
  { key: 'screenshotDir', target: 'screenshots', name: '截图目录', icon: 'shots' }
];
const byId = id => document.getElementById(id);
const mediaNarrow = window.matchMedia('(max-width: 740px)');
let currentPage = 'home';
let state = null;
let stateRequest = 0;
let lastStateCheck = 0;
let updateVisibleState = null;
let pendingSettingsFocus = '';
let pendingNewsCategory = '';
let appearanceRevision = 0;
let pendingAppearance = 0;
let appearanceWrites = Promise.resolve();
const initialSkin = document.documentElement.dataset;
let savedAppearance = { theme: initialSkin.mode || 'light', rail: initialSkin.rail || 'expanded', material: initialSkin.material || 'glass' };
let newsCache;
let newsCachedAt = 0;
let newsRequest;
let shotRequest;
const backgrounds = createBackgrounds({api, el, button, iconButton});
const updates = createUpdates({api, el, button, notify, errorText, dateTime, sizeText, readState, launch,
  settingsSection, settingsFocus, gamePathFocus, confirmAction});
const renderTools = createToolPage({api, icon, el, button, iconButton, notify, note, busy, loading, showDialog, closeOnBackdrop});

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function button(label, iconName, className, action) {
  const control = el('button', className || 'btn');
  control.type = 'button';
  if (iconName) control.append(icon(iconName, 18));
  if (label) control.append(el('span', '', label));
  if (action) control.addEventListener('click', action);
  return control;
}

function iconButton(label, iconName, action, extra = '') {
  const control = button(null, iconName, 'icon-button ' + extra, action);
  control.setAttribute('aria-label', label);
  control.title = label;
  return control;
}

function note(text, type = 'info') {
  const node = el('div', 'notice notice-' + type);
  node.setAttribute('role', type === 'error' ? 'alert' : 'status');
  node.append(icon(type === 'error' ? 'warning' : 'info', 17), el('span', '', text));
  return node;
}

function notify(message, type = 'success') {
  if (!message) return;
  const kind = ['success', 'error', 'info'].includes(type) ? type : 'info';
  const toast = el('div', 'toast toast-' + kind);
  const text = el('span', '', message);
  text.setAttribute('role', kind === 'error' ? 'alert' : 'status');
  toast.append(icon(kind === 'error' ? 'warning' : kind === 'success' ? 'check' : 'info', 19), text,
    iconButton('关闭提示', 'close', () => toast.remove(), 'toast-close'));
  byId('toasts').append(toast);
  if (kind !== 'error') window.setTimeout(() => toast.remove(), 5200);
}

function errorText(error) {
  return error instanceof Error ? error.message : String(error || '操作未能完成，请重试。');
}

async function busy(control, work, onError = message => notify(message, 'error')) {
  if (control.disabled || control.getAttribute('aria-busy') === 'true') return;
  control.setAttribute('aria-busy', 'true');
  try { return await work(); }
  catch (error) { onError(errorText(error)); }
  finally { control.removeAttribute('aria-busy'); }
}

async function api(action, payload = {}) {
  let response;
  try {
    response = await fetch('/api', {
      method: 'POST', credentials: 'same-origin', cache: 'no-store',
      headers: { 'Content-Type': 'application/json', 'X-Prelude-Key': document.querySelector('meta[name="prelude-key"]').content },
      body: JSON.stringify({ action, payload })
    });
  } catch { throw new Error('无法连接本地服务，请重新打开启动器后重试。'); }
  let result;
  try { result = await response.json(); }
  catch { throw new Error('本地服务返回了无法读取的响应（HTTP ' + response.status + '）。'); }
  if (!response.ok || result?.ok !== true) {
    const detail = typeof result?.error === 'string' ? result.error : result?.error?.message;
    throw new Error(detail || '本地服务未能完成操作（HTTP ' + response.status + '）。');
  }
  return result.data;
}

function externalUrl(value) {
  if (typeof value !== 'string' || !value.trim()) return null;
  try {
    const parsed = new URL(value);
    return ['https:', 'http:'].includes(parsed.protocol) && !parsed.username && !parsed.password ? parsed.href : null;
  } catch { return null; }
}

async function openExternal(url) {
  const safe = externalUrl(url);
  if (!safe) throw new Error('此链接无有效的网页地址。');
  await api('external.open', { url: safe });
}

function dateValue(value) {
  if (value === null || value === undefined || value === '') return null;
  const numeric = typeof value === 'number' || (typeof value === 'string' && /^[0-9]{10,13}$/.test(value));
  const date = new Date(numeric ? Number(value) * (Number(value) < 1e11 ? 1000 : 1) : value);
  return Number.isFinite(date.getTime()) ? date : null;
}

const localDay = new Intl.DateTimeFormat('zh-CN', { year: 'numeric', month: 'long', day: 'numeric' });
const shortDay = new Intl.DateTimeFormat('zh-CN', { month: '2-digit', day: '2-digit' });
const clock = new Intl.DateTimeFormat('zh-CN', { hour: '2-digit', minute: '2-digit', hour12: false });
function dateTime(value) {
  const date = dateValue(value);
  return date ? localDay.format(date) + ' ' + clock.format(date) : '';
}
function shortDate(value) {
  const date = dateValue(value);
  return date ? shortDay.format(date).replace('/', '-') : '';
}
function sizeText(bytes) {
  const size = Number(bytes);
  if (!Number.isFinite(size) || size < 0 || bytes == null) return '';
  if (size >= 1024 ** 2) return (size / 1024 ** 2).toFixed(1) + ' MB';
  if (size >= 1024) return Math.round(size / 1024) + ' KB';
  return size + ' B';
}
function durationText(value) {
  const seconds = Number(value);
  if (!Number.isFinite(seconds) || seconds < 0 || value == null) return '';
  if (seconds < 60) return Math.floor(seconds) + ' 秒';
  const minutes = Math.floor(seconds / 60);
  return minutes < 60 ? minutes + ' 分钟' : Math.floor(minutes / 60) + ' 小时' + (minutes % 60 ? ' ' + (minutes % 60) + ' 分钟' : '');
}

function accountName(value) {
  if (typeof value === 'string') return value.trim();
  const name = value?.name || value?.alias;
  return typeof name === 'string' ? name.trim() : '';
}

function applyAppearance(value) {
  const root = document.documentElement;
  if (value.theme) root.dataset.mode = value.theme;
  if (value.rail) root.dataset.rail = value.rail;
  if (value.material) root.dataset.material = value.material;
  const expanded = root.dataset.rail !== 'compact';
  const toggle = byId('toggle-rail');
  const label = expanded ? '收起侧栏' : '展开侧栏';
  toggle.title = label;
  toggle.setAttribute('aria-label', label);
  toggle.setAttribute('aria-expanded', String(expanded));
  for (const option of document.querySelectorAll('.appearance-option')) {
    const selected = option.dataset.mode === root.dataset.mode;
    option.setAttribute('aria-checked', String(selected));
    option.tabIndex = selected ? 0 : -1;
  }
  for (const option of document.querySelectorAll('.material-option')) {
    const selected = option.dataset.materialChoice === root.dataset.material;
    option.setAttribute('aria-pressed', String(selected));
    option.tabIndex = selected ? 0 : -1;
  }
}

function changeAppearance(change) {
  const revision = ++appearanceRevision;
  pendingAppearance++;
  applyAppearance(change);
  // A rapid sequence of clicks must reach SQLite in the order the player made them.
  appearanceWrites = appearanceWrites.then(async () => {
    try { savedAppearance = await api('appearance.set', change); }
    catch (error) { notify(errorText(error), 'error'); }
    finally {
      pendingAppearance--;
      if (revision === appearanceRevision) applyAppearance(savedAppearance);
    }
  });
}

function updateChrome() {
  const account = accountName(state?.activeAccount);
  const switcher = byId('account-switch');
  switcher.title = account ? '当前账号：' + account : '管理账号';
  switcher.setAttribute('aria-label', switcher.title);
  switcher.replaceChildren(icon('user', 18));
  switcher.append(el('span', 'header-account-name', account || '管理账号'));
  byId('app-version').textContent = state?.version ? 'v' + String(state.version).replace(/^v/i, '') : '数据目录';
}

async function readState(rescan = false) {
  const request = ++stateRequest;
  const skinRevision = appearanceRevision;
  lastStateCheck = Date.now();
  try {
    const next = await api('state', rescan ? { refresh: true } : {});
    if (request === stateRequest) {
      if (state && ['version', 'launcherVersion'].some(key => state.game?.[key] !== next.game?.[key])) backgrounds.refresh();
      state = next;
      if (next.appearance && !pendingAppearance && skinRevision === appearanceRevision) {
        savedAppearance = next.appearance;
        applyAppearance(savedAppearance);
      }
      byId('service-error').hidden = true;
      updateChrome();
      updates.sync(next);
      updateVisibleState?.();
    }
    return next;
  } catch (error) {
    if (request === stateRequest) {
      const slot = byId('service-error');
      const problem = note('本地状态读取失败：' + errorText(error), 'error');
      const retry = button('重试', 'refresh', 'text-button', () => busy(retry, readState, () => {}));
      problem.append(retry);
      slot.replaceChildren(problem);
      slot.hidden = false;
    }
    throw error;
  }
}

function loading(text) {
  const row = el('div', 'loading-row');
  row.setAttribute('role', 'status');
  row.append(el('span', 'spinner'), el('span', '', text));
  return row;
}

function emptyState(symbol, title, detail, compact = false) {
  const block = el('div', 'empty-state' + (compact ? ' compact-empty' : ''));
  const mark = el('span', 'empty-mark');
  mark.append(icon(symbol, compact ? 22 : 29));
  block.append(mark, el('strong', '', title));
  if (detail) block.append(el('p', '', detail));
  return block;
}

function showDrawer(open, returnFocus = true) {
  const shown = open && mediaNarrow.matches;
  const sidebar = byId('sidebar');
  document.body.classList.toggle('drawer-open', shown);
  byId('nav-scrim').hidden = !shown;
  byId('menu-toggle').setAttribute('aria-expanded', String(shown));
  sidebar.inert = mediaNarrow.matches && !shown;
  if (shown) { sidebar.setAttribute('role', 'dialog'); sidebar.setAttribute('aria-modal', 'true'); }
  else { sidebar.removeAttribute('role'); sidebar.removeAttribute('aria-modal'); }
  byId('canvas').inert = shown;
  if (shown) (sidebar.querySelector('[aria-current="page"]') || byId('close-nav')).focus();
  else if (returnFocus && mediaNarrow.matches) byId('menu-toggle').focus();
}

function navigate(page) {
  if (!Object.prototype.hasOwnProperty.call(pages, page)) return;
  if (location.hash === '#' + page) {
    if (document.body.classList.contains('drawer-open')) showDrawer(false);
    return;
  }
  location.hash = page;
}

function positionNavIndicator() {
  const nav = byId('navigation');
  const selected = nav.querySelector('[aria-current="page"]');
  if (!selected) return;
  const box = selected.getBoundingClientRect();
  const center = box.top - nav.getBoundingClientRect().top + box.height / 2;
  nav.style.setProperty('--indicator-y', center + 'px');
}

function commandEntries() {
  const aliases = {
    home: ['首页', 'shou ye', 'qi cheng da ting'], news: ['guan fang xin wen', 'xin wen', '官方动态'],
    tools: ['工具箱', '收藏', '网站', '进化', '图鉴', '地图', '攻略', 'gong ju yu gong lue', 'gong ju', 'gong lue', 'tu jian', 'shou cang', 'wang zhan'],
    shots: ['截图', 'jie tu ku', 'xiang ce'], settings: ['zi yuan yu she zhi', 'she zhi'],
    accounts: ['zhang hao dang an', 'dang an', '选择账号', '切换账号', '切换档案', 'xuan ze zhang hao'], observations: ['guan ce ji lu', 'chou ka', '抽卡'],
    events: ['huo dong ji lu'], dust: ['ri du chen ying', 'chen ying', '战绩']
  };
  const routes = Object.entries(pages).map(([id, [shortName, label]]) => ({
    id, label, icon: id, group: '页面', keywords: [shortName, ...aliases[id]],
    run() {
      if (currentPage !== id) { navigate(id); return; }
      byId('page-title').focus({preventScroll: true});
      window.scrollTo({top: 0});
    }
  }));
  return routes.concat([
    {id: 'wallpapers', label: '打开背景库', group: '常用操作', icon: 'shots', keywords: ['壁纸', '封面', 'bei jing ku', 'bi zhi', 'background'],
      run: () => backgrounds.openLibrary(byId('open-commands'))},
    {id: 'appearance', label: '切换界面外观', group: '常用操作', icon: 'appearance', keywords: ['主题', '深色', '浅色', '跟随系统', '磨砂', '实色', '窗口材质', 'jie mian wai guan', 'wai guan', 'mo sha', 'theme', 'glass'],
      run: () => settingsFocus('.appearance-option[aria-checked="true"]')},
    {id: 'game-path', label: '定位游戏目录', group: '常用操作', icon: 'locate', keywords: ['安装路径', 'ding wei you xi mu lu', 'lu jing', 'install'],
      run: () => gamePathFocus('gameDir')},
    {id: 'game-updates', label: '游戏版本管理', group: '常用操作', icon: 'download',
      keywords: ['检查更新', '预下载', 'ban ben', 'geng xin', 'yu xia zai'], run: updates.open},
    {id: 'backup', label: '数据与备份', group: '常用操作', icon: 'archive', keywords: ['导入', '导出', '迁移', 'shu ju yu bei fen', 'bei fen', 'backup'],
      run: () => settingsFocus('#export-backup')}
  ]);
}

function buildChrome() {
  setupAppearanceFlyout(byId('open-appearance'));
  const commandsTrigger = byId('open-commands');
  commandsTrigger.prepend(icon('search', 17));
  if (/Mac|iPhone|iPad/.test(navigator.platform)) commandsTrigger.querySelector('kbd').textContent = '⌘ K';
  createCommands({trigger: commandsTrigger, getEntries: commandEntries});
  const brand = el('img', 'brand-mark');
  brand.alt = '';
  brand.src = '/icon.svg';
  brand.addEventListener('error', () => document.querySelector('.brand-emblem').replaceChildren(icon('compass', 34)), { once: true });
  document.querySelector('.brand-emblem').append(brand);
  document.querySelector('.brand').addEventListener('click', () => {
    if (currentPage === 'home' && document.body.classList.contains('drawer-open')) showDrawer(false);
  });
  document.querySelector('.local-mark').append(icon('archive', 20));
  document.querySelector('.local-open').append(icon('external', 15));
  const nav = byId('navigation');
  const indicator = el('span', 'nav-indicator');
  indicator.setAttribute('aria-hidden', 'true');
  nav.append(indicator);
  const groups = [['工作台', ['home', 'news', 'shots', 'tools', 'settings']], ['旅途记录', ['accounts', 'observations', 'events', 'dust']]];
  for (const [label, entries] of groups) {
    const group = el('div', 'nav-group');
    const heading = el('p', 'nav-label', label);
    group.append(heading);
    for (const page of entries) {
      const link = el('a', 'nav-link');
      link.href = '#' + page;
      link.dataset.page = page;
      link.title = pages[page][1];
      link.dataset.label = pages[page][1];
      link.setAttribute('aria-label', pages[page][1]);
      link.append(icon(page, 20), el('span', '', pages[page][0]));
      link.addEventListener('click', () => {
        if (page === currentPage && document.body.classList.contains('drawer-open')) showDrawer(false);
      });
      group.append(link);
    }
    nav.append(group);
  }
  nav.addEventListener('keydown', event => {
    const link = event.target.closest('.nav-link');
    if (!link || event.altKey || event.ctrlKey || event.metaKey) return;
    const links = Array.from(nav.querySelectorAll('.nav-link'));
    const index = links.indexOf(link);
    let target;
    switch (event.key) {
      case 'ArrowDown': target = (index + 1) % links.length; break;
      case 'ArrowUp': target = (index + links.length - 1) % links.length; break;
      case 'Home': target = 0; break;
      case 'End': target = links.length - 1; break;
      default: return;
    }
    event.preventDefault();
    links[target].focus();
  });
  new ResizeObserver(positionNavIndicator).observe(nav);
  document.fonts.ready.then(positionNavIndicator);
  const toggleRail = byId('toggle-rail');
  toggleRail.append(icon('sidebar', 18));
  toggleRail.addEventListener('click', () => changeAppearance({ rail: document.documentElement.dataset.rail === 'compact' ? 'expanded' : 'compact' }));
  applyAppearance(savedAppearance);
  const menu = byId('menu-toggle');
  menu.append(icon('menu', 21));
  menu.addEventListener('click', () => showDrawer(true));
  byId('close-nav').append(icon('close', 19));
  byId('close-nav').addEventListener('click', () => showDrawer(false));
  byId('nav-scrim').addEventListener('click', () => showDrawer(false));
  const resizeDrawer = () => {
    const hidFocus = mediaNarrow.matches && byId('sidebar').contains(document.activeElement);
    showDrawer(false, hidFocus);
    positionNavIndicator();
  };
  if (mediaNarrow.addEventListener) mediaNarrow.addEventListener('change', resizeDrawer);
  else mediaNarrow.addListener(resizeDrawer);
  document.addEventListener('keydown', event => {
    if (!document.body.classList.contains('drawer-open')) return;
    if (event.key === 'Escape') { showDrawer(false); return; }
    if (event.key !== 'Tab') return;
    const stops = Array.from(byId('sidebar').querySelectorAll('a[href], button:not(:disabled)'))
      .filter(control => control.getClientRects().length > 0);
    const first = stops[0];
    const last = stops[stops.length - 1];
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
  });
  document.querySelector('.skip-link').addEventListener('click', event => {
    event.preventDefault();
    byId('main').focus();
    window.scrollTo({ top: 0 });
  });
  const dataButton = byId('open-data');
  dataButton.addEventListener('click', () => busy(dataButton, () => api('folder.open', { target: 'data' })));
  byId('account-switch').addEventListener('click', () => navigate('accounts'));
  showDrawer(false, false);
  updateChrome();
}

function renderPage(focus = true) {
  const route = location.hash.slice(1);
  const previous = currentPage;
  currentPage = Object.prototype.hasOwnProperty.call(pages, route) ? route : 'home';
  document.body.dataset.page = currentPage;
  if (currentPage !== 'settings') pendingSettingsFocus = '';
  updateVisibleState = null;
  updates.detach();
  const host = el('div', 'view view-' + currentPage);
  if (focus && previous !== currentPage) {
    const order = Object.keys(pages);
    host.dataset.direction = order.indexOf(currentPage) < order.indexOf(previous) ? 'back' : 'forward';
    host.classList.add('page-enter');
  }
  byId('home-stage').replaceChildren();
  byId('page-content').replaceChildren(host);
  byId('page-title').textContent = pages[currentPage][1];
  document.title = pages[currentPage][1] + ' · 星原序曲';
  for (const link of byId('navigation').querySelectorAll('[data-page]')) {
    if (link.dataset.page === currentPage) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
  showDrawer(false, false);
  positionNavIndicator();
  if (focus) { byId('page-title').focus({ preventScroll: true }); window.scrollTo({ top: 0 }); }
  try {
    if (currentPage === 'home') renderHome(host);
    else if (currentPage === 'news') renderNews(host);
    else if (currentPage === 'shots') renderShots(host);
    else if (currentPage === 'tools') renderTools(host);
    else if (currentPage === 'settings') renderSettings(host);
    else Promise.resolve(renderRecords(host, currentPage, api, { notify, navigate, refresh: readState })).catch(error => {
      if (host.isConnected) host.replaceChildren(note(errorText(error), 'error'));
    });
  } catch (error) { host.replaceChildren(note(errorText(error), 'error')); }
}

function newsData(force = false) {
  const lifetime = newsCache?.stale || !newsCache?.items?.length ? 60000 : 15 * 60000;
  if (!force && newsCache && Date.now() - newsCachedAt < lifetime) return Promise.resolve(newsCache);
  if (newsRequest && (!force || newsRequest.force)) return newsRequest.promise;
  const pending = { force };
  pending.promise = api('news', { refresh: force }).then(value => {
    if (newsRequest === pending) { newsCache = value; newsCachedAt = Date.now(); }
    return value;
  }).finally(() => { if (newsRequest === pending) newsRequest = null; });
  newsRequest = pending;
  return pending.promise;
}

function screenshots() {
  if (shotRequest) return shotRequest;
  shotRequest = api('screenshots').then(async rows => {
    // The service orders by the original file timestamp, including sub-millisecond ties.
    const items = (Array.isArray(rows) ? rows : [])
      .filter(shot => shot && shot.id !== undefined && shot.id !== null && String(shot.id) !== '');
    const directoryIssue = items.length ? '' : (await readState(true))?.game?.issues?.screenshotDir;
    return { items, directoryIssue };
  }).finally(() => { shotRequest = null; });
  return shotRequest;
}

function emptyAlbum(directoryIssue, compact = false) {
  const title = directoryIssue ? '截图目录未就绪' : (compact ? '还没有截图' : '还没有游戏截图');
  const detail = directoryIssue || (compact ? '游戏截图会出现在这里。' : '在游戏中拍摄后刷新，或指定已有的截图目录。');
  const empty = emptyState('shots', title, detail, compact);
  if (directoryIssue || !compact) {
    empty.append(button('设置截图目录', 'folder', compact ? 'text-button' : 'btn btn-outline', () => gamePathFocus('screenshotDir')));
  }
  return empty;
}

function settingsFocus(selector) {
  pendingSettingsFocus = selector;
  if (currentPage === 'settings') focusSettingsTarget();
  else navigate('settings');
}

function gamePathFocus(key) { settingsFocus('#path-' + key); }

function focusSettingsTarget() {
  if (!pendingSettingsFocus) return;
  const control = document.querySelector(pendingSettingsFocus);
  if (control && !control.matches(':disabled')) {
    control.focus();
    pendingSettingsFocus = '';
  }
}

function launch(target, control) {
  return busy(control, async () => {
    const game = target === 'game';
    const executable = game ? 'gameExe' : 'launcherExe';
    const current = state?.game?.[executable] ? state : await readState(true);
    if (!current?.game?.[executable]) {
      notify(game ? '尚未定位游戏，请选择游戏安装目录。' : '尚未定位官方启动器，请选择其安装目录。', 'info');
      gamePathFocus(game ? 'gameDir' : 'launcherDir');
      return;
    }
    const result = await api('launch', { target });
    notify(typeof result?.message === 'string' ? result.message : game ? '已启动游戏。' : '已打开官方启动器。');
    await readState();
  });
}

function launchSplit(play) {
  const split = el('div', 'launch-split');
  const toggle = iconButton('更多启动选项', 'down', () => menu.hidden ? openMenu() : closeMenu(true), 'launch-options');
  const menu = el('div', 'launch-menu');
  menu.id = 'launch-menu';
  menu.setAttribute('role', 'menu');
  menu.setAttribute('aria-label', '启动选项');
  menu.hidden = true;
  toggle.setAttribute('aria-controls', menu.id);
  toggle.setAttribute('aria-haspopup', 'menu');
  toggle.setAttribute('aria-expanded', 'false');
  const official = button('官方启动器', 'launcher', '', () => {
    closeMenu(true);
    launch('launcher', official);
  });
  const folder = button('打开游戏目录', 'folder', '', () => {
    closeMenu(true);
    if (state?.game?.gameDir) busy(folder, () => api('folder.open', {target: 'game'}));
    else gamePathFocus('gameDir');
  });
  const versions = button('游戏版本管理', 'download', '', () => {
    closeMenu(true);
    updates.open();
  });
  const items = [official, folder, versions];
  for (const item of items) {
    item.setAttribute('role', 'menuitem');
    item.tabIndex = -1;
    menu.append(item);
  }
  const outside = event => {
    if (split.contains(event.target)) return;
    const clickedControl = event.target.closest('a[href], button, input, select, textarea, label, summary, [contenteditable="true"], [tabindex]:not([tabindex="-1"])');
    const returnFocus = !clickedControl && menu.contains(document.activeElement);
    closeMenu(false);
    if (returnFocus) requestAnimationFrame(() => {
      const active = document.activeElement;
      if (toggle.isConnected && menu.hidden && (active === document.body || active === byId('main'))) toggle.focus({preventScroll: true});
    });
  };
  const leave = () => closeMenu(false);
  function closeMenu(restoreFocus) {
    if (menu.hidden) return;
    menu.hidden = true;
    toggle.setAttribute('aria-expanded', 'false');
    document.removeEventListener('pointerdown', outside, true);
    window.removeEventListener('hashchange', leave);
    if (restoreFocus && toggle.isConnected) toggle.focus({preventScroll: true});
  }
  function openMenu(last = false) {
    folder.lastElementChild.textContent = state?.game?.gameDir ? '打开游戏目录' : '定位游戏目录';
    menu.hidden = false;
    toggle.setAttribute('aria-expanded', 'true');
    document.addEventListener('pointerdown', outside, true);
    window.addEventListener('hashchange', leave);
    items[last ? items.length - 1 : 0].focus({preventScroll: true});
  }
  toggle.addEventListener('keydown', event => {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      openMenu(event.key === 'ArrowUp');
    }
  });
  menu.addEventListener('keydown', event => {
    const index = items.indexOf(document.activeElement);
    let next;
    switch (event.key) {
      case 'ArrowDown': next = (index + 1) % items.length; break;
      case 'ArrowUp': next = (index + items.length - 1) % items.length; break;
      case 'Home': next = 0; break;
      case 'End': next = items.length - 1; break;
      case 'Escape': event.preventDefault(); closeMenu(true); return;
      case 'Tab': closeMenu(true); return;
      default: return;
    }
    event.preventDefault();
    items[next].focus();
  });
  split.addEventListener('focusout', event => {
    if (!split.contains(event.relatedTarget)) closeMenu(false);
  });
  split.append(play, toggle, menu);
  return split;
}

function homePanel(title, page) {
  const panel = el('section', 'panel home-panel');
  const head = el('div', 'panel-heading');
  const link = el('a', 'more-link');
  link.href = '#' + page;
  link.setAttribute('aria-label', '查看全部' + title);
  link.append(el('span', '', '查看全部'), icon('chevron', 14));
  head.append(el('h2', '', title), link);
  const body = el('div', 'preview-body');
  panel.append(head, body);
  return { panel, head, link, body };
}

function renderHomeNews(section, data) {
  const items = (Array.isArray(data?.items) ? data.items : []).filter(item => item?.title);
  if (!items.length) {
    section.body.replaceChildren(emptyState('news', '暂无官方新闻', data?.message || '可在新闻页刷新或查看官方来源。', true));
    return;
  }
  const categories = [...new Set(items.map(item => item.category).filter(Boolean))];
  // Keep the home preview compact. The full feed retains all publisher categories.
  const offered = [...new Set(['活动', '公告', ...categories].filter(name => categories.includes(name)))].slice(0, 2);
  const tabs = el('div', 'home-news-filters');
  tabs.setAttribute('role', 'tablist');
  tabs.setAttribute('aria-label', '首页新闻分类');
  if (data.stale) section.body.before(el('div', 'preview-cache', '当前显示缓存内容'));
  let selected = '';
  function select(category) {
    selected = category;
    const shown = category ? items.filter(row => row.category === category) : items;
    const nodes = shown.slice(0, 3).map((item, index) => {
      const row = articleRow(item, index !== 0);
      if (index === 0) row.classList.add('home-news-feature');
      return row;
    });
    section.body.replaceChildren(...nodes);
    for (const tab of tabs.children) {
      const active = tab.dataset.category === selected;
      tab.setAttribute('aria-selected', String(active));
      tab.tabIndex = active ? 0 : -1;
      if (active) section.body.setAttribute('aria-labelledby', tab.id);
    }
  }
  if (categories.length > 1) {
    section.body.id = 'home-news-results';
    section.body.style.setProperty('--preview-rows', Math.min(2, items.length - 1));
    section.body.setAttribute('role', 'tabpanel');
    ['', ...offered].forEach((name, index) => {
      const tab = button(name || '全部', null, 'home-news-tab', () => select(name));
      tab.id = 'home-news-tab-' + index;
      tab.dataset.category = name;
      tab.setAttribute('role', 'tab');
      tab.setAttribute('aria-controls', section.body.id);
      tabs.append(tab);
    });
    tabs.addEventListener('keydown', event => {
      const buttons = Array.from(tabs.children);
      const index = buttons.indexOf(event.target);
      if (index < 0 || event.altKey || event.ctrlKey || event.metaKey) return;
      let next;
      switch (event.key) {
        case 'ArrowLeft': next = (index + buttons.length - 1) % buttons.length; break;
        case 'ArrowRight': next = (index + 1) % buttons.length; break;
        case 'Home': next = 0; break;
        case 'End': next = buttons.length - 1; break;
        default: return;
      }
      event.preventDefault();
      select(buttons[next].dataset.category);
      buttons[next].focus();
    });
    section.head.insertBefore(tabs, section.link);
    section.link.addEventListener('click', event => {
      if (!event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) pendingNewsCategory = selected;
    });
  }
  select('');
}

function renderHome(host) {
  const hero = el('section', 'hero');
  hero.setAttribute('aria-label', '游戏启动');
  const content = el('div', 'hero-content');
  const titleGroup = el('div', 'hero-heading');
  const wordmark = el('div', 'game-wordmark');
  const word = el('span', '', 'Azur Promilia');
  word.lang = 'en';
  wordmark.append(icon('sparkle', 15), word);
  const heroTitle = el('h2', 'game-title');
  heroTitle.append(document.createTextNode('蓝色星原'), el('span', 'game-subtitle', '：旅谣'));
  const status = el('div', 'game-status');
  const dot = el('span', 'status-light');
  const statusText = el('span');
  const actions = el('div', 'hero-actions');
  let starting = false;
  const play = button('启动游戏', 'play', 'hero-play', async () => {
    if (starting) return;
    if (state && !state.game?.gameExe) { gamePathFocus('gameDir'); return; }
    starting = true;
    syncPlay();
    try { await launch('game', play); }
    finally { starting = false; if (host.isConnected) syncPlay(); }
  });
  const split = launchSplit(play);
  actions.append(split);
  const version = updates.home(syncPlay, split);
  status.append(dot, statusText, version);
  titleGroup.append(wordmark, heroTitle, status);
  const lastSession = el('span', 'hero-last-session');
  lastSession.hidden = true;
  actions.append(lastSession);
  content.append(titleGroup, actions);
  const mediaNote = el('p', 'hero-media-note');
  mediaNote.dataset.backgroundNote = '';
  mediaNote.setAttribute('role', 'status');
  mediaNote.hidden = true;
  hero.append(content, backgrounds.toolsBar(), mediaNote);
  const previews = el('div', 'home-previews');
  const news = homePanel('官方新闻', 'news');
  const shots = homePanel('最近截图', 'shots');
  news.panel.classList.add('home-news');
  shots.panel.classList.add('home-shots');
  news.body.append(loading('正在读取新闻…'));
  shots.body.append(loading('正在读取截图…'));
  previews.append(news.panel, shots.panel);
  const sessions = el('section', 'panel session-panel');
  sessions.hidden = true;
  byId('home-stage').replaceChildren(hero);
  host.append(previews, sessions);
  function syncPlay() {
    const game = state?.game;
    const lock = updates.launchLock();
    const message = lock || (!state ? '正在读取安装状态…' : state.running ? '游戏运行中' :
      game?.gameExe ? updates.homeStatus() : '尚未定位游戏');
    if (statusText.textContent !== message) statusText.textContent = message;
    dot.classList.toggle('ready', !lock && Boolean(game?.gameExe || state?.running));
    play.toggleAttribute('disabled', !state || Boolean(state.running || lock));
    const ready = Boolean(game?.gameExe);
    const actionIcon = ready || !state ? 'play' : 'locate';
    if (play.dataset.icon !== actionIcon) {
      play.firstElementChild.replaceWith(icon(actionIcon, 18));
      play.dataset.icon = actionIcon;
    }
    const label = state?.running ? '游戏运行中' : starting ? '正在启动…' : ready || !state ? '启动游戏' : '定位游戏';
    if (play.lastElementChild.textContent !== label) play.lastElementChild.textContent = label;
  }
  const sync = () => {
    const accountId = state?.activeAccount?.id;
    const previous = accountId && state.sessions?.find(row => row?.end && row.accountId === accountId && dateValue(row.start));
    lastSession.hidden = !previous || Boolean(state?.running);
    if (!lastSession.hidden) {
      const length = durationText(previous.duration);
      lastSession.textContent = ['上次游玩', shortDate(previous.start), length].filter(Boolean).join(' · ');
      lastSession.title = [accountName(previous.account), dateTime(previous.start), length].filter(Boolean).join(' · ');
    }
    backgrounds.sync();
    renderSessions(sessions, state?.sessions);
  };
  updateVisibleState = sync;
  sync();
  newsData().then(data => {
    if (!host.isConnected) return;
    renderHomeNews(news, data);
  }).catch(error => { if (host.isConnected) news.body.replaceChildren(note(errorText(error), 'error')); });
  screenshots().then(({ items, directoryIssue }) => {
    if (!host.isConnected) return;
    shots.body.replaceChildren();
    if (!items.length) { shots.body.append(emptyAlbum(directoryIssue, true)); return; }
    const strip = el('div', 'shot-strip');
    for (let i = 0; i < Math.min(items.length, 2); i++) strip.append(shotTile(items, i, true));
    shots.body.append(strip);
  }).catch(error => { if (host.isConnected) shots.body.replaceChildren(note(errorText(error), 'error')); });
}

function renderSessions(host, rawSessions) {
  // Sessions already arrive newest first. Only parse the four rows the panel needs.
  const rows = [];
  for (const row of Array.isArray(rawSessions) ? rawSessions : []) {
    if (row && dateValue(row.start)) rows.push(row);
    if (rows.length === 4) break;
  }
  host.hidden = !rows.length;
  if (!rows.length) return;
  const head = el('div', 'panel-heading');
  head.append(el('h2', '', '最近游玩'));
  const list = el('ul', 'session-list');
  for (const row of rows) {
    const li = el('li');
    const context = el('span', 'session-start');
    context.append(icon('clock', 16), el('span', '', dateTime(row.start)));
    li.append(context);
    const name = accountName(row.account);
    if (name) li.append(el('span', 'session-account', name));
    const length = row.end ? durationText(row.duration) : state?.running ? '进行中' : '';
    if (length) li.append(el('span', 'session-duration', length));
    list.append(li);
  }
  host.replaceChildren(head, list);
}

function articleRow(item, compact = false) {
  const url = externalUrl(item.url);
  const row = el(url ? 'button' : 'div', 'article-row' + (compact ? ' compact-article' : ''));
  if (url) {
    row.type = 'button';
    row.addEventListener('click', () => busy(row, () => openExternal(url)));
  }
  if (!compact && externalUrl(item.image)) {
    const image = el('img', 'news-thumb');
    image.src = externalUrl(item.image);
    image.loading = 'lazy';
    image.referrerPolicy = 'no-referrer';
    image.alt = '';
    image.addEventListener('error', () => image.remove(), { once: true });
    row.append(image);
  }
  const copy = el('span', 'article-copy');
  const tag = item.category ? el('span', 'category-tag', item.category) : null;
  const title = el('span', 'article-title', item.title);
  title.title = String(item.title);
  const day = dateValue(item.date);
  const date = el('time', 'article-date', day ? (compact ? shortDate(day) : localDay.format(day)) : item.date || '');
  if (day) date.dateTime = day.toISOString();
  if (compact) {
    if (tag) copy.append(tag);
    copy.append(title);
    row.append(copy);
    if (date.textContent) row.append(date);
  } else {
    const meta = el('span', 'article-meta');
    if (tag) meta.append(tag);
    if (date.textContent) meta.append(date);
    copy.append(meta, title);
    row.append(copy);
    if (url) row.append(icon('external', 17));
  }
  return row;
}

function renderNews(host) {
  const panel = el('section', 'panel content-panel news-panel');
  const toolbar = el('div', 'section-toolbar');
  const source = el('div', 'toolbar-title');
  source.append(icon('news', 22), el('h2', '', '新闻列表'));
  const actions = el('div', 'button-row');
  let sourceUrl = null;
  const goSource = button('官方来源', 'external', 'btn btn-soft', () => busy(goSource, () => openExternal(sourceUrl)));
  goSource.hidden = true;
  const refreshNews = button('刷新', 'refresh', 'btn btn-outline', () => busy(refreshNews, () => load(true)));
  actions.append(goSource, refreshNews);
  toolbar.append(source, actions);
  const status = el('div', 'news-status');
  const filterBar = el('div', 'filter-bar');
  filterBar.setAttribute('role', 'group');
  filterBar.setAttribute('aria-label', '按新闻分类筛选');
  const list = el('div', 'news-list');
  panel.append(toolbar, status, filterBar, list);
  host.append(panel);
  let selected = pendingNewsCategory;
  pendingNewsCategory = '';
  let rows = [];
  let request = 0;
  const filter = () => {
    const matches = selected ? rows.filter(row => row.category === selected) : rows;
    list.replaceChildren();
    if (!matches.length) list.append(emptyState('news', '暂无官方新闻', '可刷新列表或打开官方来源。'));
    else for (const item of matches) list.append(articleRow(item));
    for (const chip of filterBar.children) chip.setAttribute('aria-pressed', String(chip.dataset.category === selected));
  };
  const load = async force => {
    const active = ++request;
    if (!rows.length) list.replaceChildren(loading('正在读取官方新闻…'));
    refreshNews.setAttribute('aria-busy', 'true');
    try {
      const data = await newsData(force);
      if (active !== request || !host.isConnected) return;
      if (data?.offline) {
        refreshNews.hidden = true;
        list.replaceChildren(emptyState('news', '离线模式', data.message));
        return;
      }
      rows = (Array.isArray(data?.items) ? data.items : []).filter(row => row?.title);
      sourceUrl = externalUrl(data?.sourceUrl);
      goSource.hidden = !sourceUrl;
      status.replaceChildren();
      if (data?.stale || data?.message) {
        const prefix = data?.stale && rows.length ? '正在显示上次保存的新闻。' : '';
        status.append(note(prefix + (data.message || (prefix ? '' : '官方来源暂时无法更新。'))));
      }
      const updated = dateTime(data?.updatedAt);
      if (updated && rows.length) status.append(el('p', 'updated', '更新于 ' + updated));
      const categories = [...new Set(rows.map(row => row.category).filter(category => typeof category === 'string' && category))];
      if (!categories.includes(selected)) selected = '';
      filterBar.replaceChildren();
      if (categories.length > 1) for (const category of ['', ...categories]) {
        const chip = button(category || '全部', null, 'filter-chip', () => { selected = category; filter(); });
        chip.dataset.category = category;
        filterBar.append(chip);
      }
      filter();
    } catch (error) {
      if (active !== request || !host.isConnected) return;
      status.replaceChildren(note(errorText(error), 'error'));
      if (!rows.length) list.replaceChildren(emptyState('news', '新闻读取失败', '可使用右上方的刷新按钮重试。'));
    } finally { if (active === request) refreshNews.removeAttribute('aria-busy'); }
  };
  load(false);
}

function shotUrl(id, thumbnail = false) {
  return (thumbnail ? '/api/media/thumb/' : '/api/media/shot/') + encodeURIComponent(String(id));
}

function shotTile(items, index, compact = false) {
  const shot = items[index];
  const name = String(shot.name || '游戏截图');
  const tile = button(null, null, 'shot-tile' + (compact ? ' compact-shot' : ''), () => openViewer(items, index, '截图大图'));
  tile.setAttribute('aria-label', '查看大图：' + name);
  const imageBox = el('span', 'shot-image');
  const img = el('img');
  img.alt = '';
  img.loading = 'lazy';
  img.decoding = 'async';
  img.src = shotUrl(shot.id, true);
  img.addEventListener('error', () => {
    const text = el('span', 'media-error', '图像读取失败');
    text.prepend(icon('shots', 19));
    imageBox.replaceChildren(text);
  }, { once: true });
  const zoom = el('span', 'shot-zoom');
  zoom.append(icon('magnify', 16));
  imageBox.append(img, zoom);
  const copy = el('span', 'shot-copy');
  const title = el('strong', '', name);
  title.title = name;
  copy.append(title);
  const taken = compact && dateValue(shot.modified);
  if (taken) {
    const stamp = el('time', 'shot-date', shortDate(taken));
    stamp.dateTime = taken.toISOString();
    copy.append(stamp);
  }
  tile.title = [name, dateTime(shot.modified), sizeText(shot.size)].filter(Boolean).join(' · ');
  tile.append(imageBox, copy);
  return tile;
}

function closeOnBackdrop(dialog) {
  dialog.addEventListener('click', event => {
    if (event.target !== dialog) return;
    const box = dialog.getBoundingClientRect();
    if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) dialog.close();
  });
}

function openViewer(items, start, label) {
  if (!items[start]) return;
  const dialog = el('dialog', 'viewer-dialog');
  dialog.setAttribute('aria-label', label);
  let index = start;
  const head = el('div', 'viewer-head');
  const names = el('div', 'viewer-caption');
  const name = el('h2');
  const meta = el('p');
  names.append(name, meta);
  const counter = el('span', 'viewer-counter');
  const close = iconButton('关闭大图', 'close', () => dialog.close(), 'viewer-button');
  head.append(names, counter, close);
  const stage = el('div', 'viewer-stage');
  const image = el('img', 'viewer-image');
  const failed = el('div', 'viewer-failed', '图片读取失败，文件可能已经移动。');
  const prev = iconButton('上一张', 'prev', () => show(index - 1), 'viewer-button viewer-prev');
  const next = iconButton('下一张', 'chevron', () => show(index + 1), 'viewer-button viewer-next');
  stage.append(image, failed, prev, next);
  const footer = el('div', 'viewer-footer');
  const result = el('div', 'viewer-result');
  result.setAttribute('role', 'status');
  const fileAction = (control, action) => {
    const id = items[index].id;
    const update = (message, error = false) => {
      if (items[index].id !== id) return;
      result.classList.toggle('is-error', error);
      result.textContent = message;
    };
    return busy(control, async () => {
      update('');
      const saved = await api(action, { id });
      if (action === 'shot.export' && saved?.saved) update('原图已保存。');
    }, message => update(message, true));
  };
  const reveal = button('在文件夹中显示', 'folder', 'btn viewer-action', () => fileAction(reveal, 'shot.reveal'));
  const exportShot = button('另存原图', 'download', 'btn viewer-action', () => fileAction(exportShot, 'shot.export'));
  footer.append(result, reveal, exportShot);
  dialog.append(head, stage, footer);
  const show = value => {
    if (value < 0 || value >= items.length) return;
    index = value;
    const shot = items[index];
    name.textContent = shot.name || '游戏截图';
    result.textContent = '';
    meta.textContent = [dateTime(shot.modified), sizeText(shot.size)].filter(Boolean).join(' · ');
    meta.hidden = !meta.textContent;
    counter.hidden = items.length < 2;
    counter.textContent = String(index + 1) + ' / ' + items.length;
    prev.hidden = next.hidden = items.length < 2;
    // Disabling the focused arrow sends key events to the document outside the dialog.
    const focused = document.activeElement;
    prev.disabled = index === 0;
    next.disabled = index === items.length - 1;
    if (focused === prev && prev.disabled) next.focus({preventScroll: true});
    if (focused === next && next.disabled) prev.focus({preventScroll: true});
    image.alt = String(shot.name || label);
    failed.hidden = true;
    image.hidden = false;
    image.src = shotUrl(shot.id);
  };
  image.addEventListener('error', () => { image.hidden = true; failed.hidden = false; });
  dialog.addEventListener('keydown', event => {
    if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
      event.preventDefault();
      show(index + (event.key === 'ArrowLeft' ? -1 : 1));
    }
  });
  closeOnBackdrop(dialog);
  dialog.addEventListener('close', () => dialog.remove(), { once: true });
  document.body.append(dialog);
  show(index);
  showDialog(dialog);
  close.focus();
}

function renderShots(host) {
  const panel = el('section', 'panel content-panel gallery-panel');
  const toolbar = el('div', 'section-toolbar');
  const title = el('div', 'toolbar-title');
  const total = el('span', 'total');
  title.append(icon('shots', 23), el('h2', '', '游戏截图'), total);
  const buttons = el('div', 'button-row');
  const open = button('打开目录', 'folder', 'btn btn-soft', () => busy(open, async () => {
    if (state && !state.game?.screenshotDir) {
      gamePathFocus('screenshotDir'); notify('请选择截图目录。', 'info'); return;
    }
    await api('folder.open', { target: 'screenshots' });
  }));
  const reload = button('刷新', 'refresh', 'btn btn-outline', () => busy(reload, load));
  buttons.append(open, reload);
  toolbar.append(title, buttons);
  const find = el('label', 'search-field');
  const query = el('input');
  query.type = 'search';
  query.placeholder = '搜索截图名称';
  query.setAttribute('aria-label', '搜索截图名称');
  find.append(icon('search', 17), query);
  find.hidden = true;
  const body = el('div', 'gallery-body');
  let photos = [];
  let directoryIssue;
  const pageSize = 36;
  let limit = pageSize;
  const draw = () => {
    const term = query.value.trim().toLocaleLowerCase();
    const matches = term ? photos.filter(s => String(s.name || '').toLocaleLowerCase().includes(term)) : photos;
    total.textContent = photos.length ? String(matches.length) + ' 张' : '';
    body.replaceChildren();
    if (!photos.length) { body.append(emptyAlbum(directoryIssue)); return; }
    if (!matches.length) {
      const empty = emptyState('shots', '没有匹配的截图', '可以尝试其他文件名。');
      empty.append(button('清除搜索', 'close', 'btn btn-outline', () => {
        query.value = ''; draw(); query.focus();
      }));
      body.append(empty);
      return;
    }
    let rendered = 0, day, grid;
    const more = button('显示更多截图', null, 'btn btn-outline load-more', () => {
      limit += pageSize;
      appendBatch()?.focus();
    });
    body.append(more);
    appendBatch();
    function appendBatch() {
      let first;
      while (rendered < limit && rendered < matches.length) {
        const modified = dateValue(matches[rendered].modified);
        const label = modified ? localDay.format(modified) : '日期未知';
        if (label !== day) {
          day = label;
          const section = el('section', 'shot-day');
          grid = el('div', 'shot-grid');
          section.append(el('h3', 'shot-day-title', label), grid);
          more.before(section);
        }
        const tile = shotTile(matches, rendered++);
        grid.append(tile);
        first ??= tile;
      }
      if (rendered === matches.length) more.remove();
      return first;
    }
  };
  const load = async () => {
    reload.setAttribute('aria-busy', 'true');
    if (!photos.length) body.replaceChildren(loading('正在读取本地截图…'));
    try {
      const album = await screenshots();
      if (!host.isConnected) return;
      photos = album.items;
      directoryIssue = album.directoryIssue;
      find.hidden = !photos.length;
      if (!photos.length) query.value = '';
      draw();
    } catch (error) {
      if (host.isConnected) body.replaceChildren(note(errorText(error), 'error'));
    } finally { reload.removeAttribute('aria-busy'); }
  };
  query.addEventListener('input', () => { limit = pageSize; draw(); });
  panel.append(toolbar, find, body);
  host.append(panel);
  load();
}

function settingsSection(symbol, title, description) {
  const panel = el('section', 'panel settings-section');
  const head = el('div', 'settings-head');
  const mark = el('span', 'feature-mark');
  mark.append(icon(symbol, 22));
  const text = el('div');
  text.append(el('h2', '', title));
  if (description) text.append(el('p', '', description));
  head.append(mark, text);
  panel.append(head);
  return panel;
}

function confirmAction({heading, subject, detail, label, symbol}) {
  return new Promise(resolve => {
    const dialog = el('dialog', 'confirm-dialog');
    dialog.setAttribute('aria-labelledby', 'confirm-heading');
    dialog.setAttribute('aria-describedby', 'confirm-subject confirm-detail');
    const head = el('div', 'confirm-head');
    const mark = el('span', 'feature-mark confirm-mark');
    mark.append(icon(symbol, 22));
    const title = el('h2', '', heading);
    title.id = 'confirm-heading';
    head.append(mark, title);
    const file = el('p', 'confirm-file', subject);
    file.id = 'confirm-subject';
    const description = el('p', 'confirm-detail', detail);
    description.id = 'confirm-detail';
    const actions = el('div', 'dialog-actions');
    const cancel = button('取消', null, 'btn btn-outline', () => dialog.close('cancel'));
    const accept = button(label, symbol, 'btn btn-primary', () => dialog.close('accept'));
    actions.append(cancel, accept);
    dialog.append(head, file, description, actions);
    dialog.addEventListener('close', () => { resolve(dialog.returnValue === 'accept'); dialog.remove(); }, { once: true });
    closeOnBackdrop(dialog);
    document.body.append(dialog);
    showDialog(dialog);
    cancel.focus();
  });
}

async function exportBackup() {
  const backup = await api('backup.export');
  const content = JSON.stringify(backup, null, 2);
  const name = 'Promilia-Prelude-backup.json';
  try {
    const result = await api('file.export', { name, content });
    if (result?.saved) notify('备份已保存。');
  } catch (error) {
    if (!/此版本没有这项操作|未知操作|不支持的操作|unknown action|unsupported action/i.test(errorText(error))) throw error;
    const blobUrl = URL.createObjectURL(new Blob([content], { type: 'application/json;charset=utf-8' }));
    const link = el('a');
    link.href = blobUrl; link.download = name;
    document.body.append(link); link.click(); link.remove();
    window.setTimeout(() => URL.revokeObjectURL(blobUrl), 30000);
    notify('已请求下载备份。');
  }
}

function installationPanel() {
  const panel = settingsSection('locate', '安装检查', '检查游戏程序与本地资源。需要修复时，可打开官方启动器。');
  const operations = el('div', 'backup-actions');
  const results = el('div', 'installation-results');
  results.setAttribute('aria-live', 'polite');
  const check = button('检查安装', 'locate', 'btn btn-outline', () => busy(check, async () => {
    results.replaceChildren(loading('正在检查本地安装…'));
    const data = await api('installation.check');
    const summary = el('div', 'installation-summary');
    const core = el('strong', '', data?.coreReady ? '核心文件已就绪' : '缺少必需文件');
    summary.append(icon(data?.coreReady ? 'check' : 'warning', 17), core);
    summary.classList.toggle('check-incomplete', !data?.coreReady);
    if (typeof data?.freeBytes === 'number' && data.freeBytes >= 0) {
      const free = data.freeBytes >= 1024 ** 3 ? (data.freeBytes / 1024 ** 3).toFixed(1) + ' GB' : sizeText(data.freeBytes);
      summary.append(el('span', 'disk-space', '可用空间 ' + free));
    }
    const checks = el('ul', 'installation-list');
    for (const item of Array.isArray(data?.items) ? data.items : []) {
      const row = el('li');
      const copy = el('div', 'check-copy');
      copy.append(el('strong', '', item.name || '安装项'));
      if (item.path) copy.append(el('code', '', item.path));
      const status = item.available ? '已找到' : item.required ? '必需文件缺失' : '未找到可选文件';
      row.append(copy, el('span', 'check-item-state' + (!item.available && item.required ? ' missing' : ''), status));
      checks.append(row);
    }
    results.replaceChildren(summary, checks);
  }, message => results.replaceChildren(note(message, 'error'))));
  const launcher = button('官方启动器', 'external', 'btn btn-soft', () => launch('launcher', launcher));
  operations.append(check, launcher);
  panel.append(operations, results);
  return panel;
}

function arrowChoices(event) {
  if (event.altKey || event.ctrlKey || event.metaKey) return;
  const options = Array.from(event.currentTarget.children);
  const index = options.indexOf(event.target);
  if (index < 0) return;
  let next;
  switch (event.key) {
    case 'ArrowLeft': case 'ArrowUp': next = (index + options.length - 1) % options.length; break;
    case 'ArrowRight': case 'ArrowDown': next = (index + 1) % options.length; break;
    case 'Home': next = 0; break;
    case 'End': next = options.length - 1; break;
    default: return;
  }
  event.preventDefault();
  options[next].focus({preventScroll: true});
  options[next].click();
}

function appearanceControls() {
  const controls = el('div', 'appearance-controls');
  function group(label, className, role) {
    const field = el('div', 'appearance-field');
    const options = el('div', className);
    options.setAttribute('role', role);
    options.setAttribute('aria-label', label);
    options.addEventListener('keydown', arrowChoices);
    field.append(el('span', 'appearance-label', label), options);
    controls.append(field);
    return options;
  }
  const themes = group('主题', 'appearance-options', 'radiogroup');
  for (const [mode, name] of [['light', '浅色'], ['dark', '深色'], ['system', '跟随系统']]) {
    const option = button('', null, 'appearance-option', () => changeAppearance({theme: mode}));
    option.dataset.mode = mode;
    option.setAttribute('role', 'radio');
    const swatch = el('span', 'appearance-swatch');
    swatch.dataset.mode = mode;
    swatch.setAttribute('aria-hidden', 'true');
    option.append(swatch, el('span', '', name), icon('check', 15));
    themes.append(option);
  }
  const materials = group('窗口材质', 'material-options', 'group');
  for (const [material, name] of [['glass', '磨砂'], ['solid', '实色']]) {
    const option = button('', null, 'material-option', () => changeAppearance({material}));
    option.dataset.materialChoice = material;
    const swatch = el('span', 'material-swatch');
    swatch.setAttribute('aria-hidden', 'true');
    option.append(swatch, el('span', '', name), icon('check', 15));
    materials.append(option);
  }
  const policy = el('p', 'material-policy', '系统已减少透明效果，当前使用实色。');
  controls.append(policy);
  return controls;
}

function appearancePanel() {
  const panel = settingsSection('appearance', '界面外观');
  panel.append(appearanceControls());
  return panel;
}

function setupAppearanceFlyout(trigger) {
  trigger.append(icon('appearance', 18));
  let dismiss = null;
  trigger.addEventListener('click', () => {
    if (dismiss) { dismiss(true); return; }
    const panel = el('section', 'appearance-flyout');
    panel.id = 'appearance-flyout';
    panel.setAttribute('role', 'dialog');
    panel.setAttribute('aria-labelledby', 'appearance-flyout-title');
    const head = el('header', 'appearance-flyout-head');
    const title = el('h2', '', '界面外观');
    title.id = 'appearance-flyout-title';
    const close = iconButton('关闭外观', 'close', () => leave(true));
    head.append(title, close);
    panel.append(head, appearanceControls());
    const nativePopover = typeof panel.showPopover === 'function';
    if (nativePopover) panel.setAttribute('popover', 'manual');
    trigger.after(panel);
    trigger.setAttribute('aria-controls', panel.id);
    trigger.setAttribute('aria-expanded', 'true');
    if (nativePopover) panel.showPopover();
    applyAppearance({});
    const abort = new AbortController();
    function place() {
      const box = trigger.getBoundingClientRect();
      if (box.bottom <= 0 || box.top >= innerHeight) { leave(false); return; }
      const margin = 12;
      const right = document.documentElement.clientWidth - margin;
      panel.style.left = Math.max(margin, Math.min(box.right, right) - panel.offsetWidth) + 'px';
      const below = box.bottom + 8;
      panel.style.top = (below + panel.offsetHeight <= innerHeight - margin ? below : Math.max(margin, box.top - panel.offsetHeight - 8)) + 'px';
    }
    function leave(restore) {
      abort.abort();
      dismiss = null;
      trigger.removeAttribute('aria-controls');
      trigger.setAttribute('aria-expanded', 'false');
      panel.remove();
      if (restore) trigger.focus({preventScroll: true});
    }
    dismiss = leave;
    place();
    document.addEventListener('pointerdown', event => {
      if (!panel.contains(event.target) && !trigger.contains(event.target)) leave(false);
    }, {capture: true, signal: abort.signal});
    document.addEventListener('focusin', event => {
      if (!panel.contains(event.target) && !trigger.contains(event.target)) leave(false);
    }, {signal: abort.signal});
    document.addEventListener('keydown', event => {
      if (event.key === 'Escape' && !event.isComposing) { event.preventDefault(); leave(true); }
    }, {signal: abort.signal});
    window.addEventListener('hashchange', () => leave(false), {signal: abort.signal});
    window.addEventListener('resize', place, {signal: abort.signal});
    window.addEventListener('scroll', place, {passive: true, signal: abort.signal});
    panel.querySelector('[aria-checked="true"]').focus({preventScroll: true});
  });
}

function renderSettings(host) {
  const directories = settingsSection('folder', '安装与资源目录', '留空时自动查找。手动选择目录后，点击保存设置。');
  const form = el('form', 'path-form');
  const fields = el('fieldset', 'path-fields');
  const legend = el('legend', 'sr-only', '游戏、启动器和截图库目录');
  fields.append(legend);
  const fieldsByKey = new Map();
  const dirty = new Set();
  let saving = false;
  const formResult = el('div', 'form-result');
  const showFailure = message => formResult.replaceChildren(note(message, 'error'));
  const save = button('保存设置', 'check', 'btn btn-primary');
  save.type = 'submit';
  const settingsKeys = pathFields.map(field => field.key);
  const persist = async key => {
    if (saving) return;
    saving = true;
    fields.disabled = true;
    save.disabled = true;
    save.setAttribute('aria-busy', 'true');
    formResult.replaceChildren();
    try {
      const values = key ? { [key]: '' } : Object.fromEntries(settingsKeys.map(k => [k, fieldsByKey.get(k).input.value.trim()]));
      await api('settings.save', values);
      if (key !== 'screenshotDir') backgrounds.refresh();
      for (const k of (key ? [key] : settingsKeys)) dirty.delete(k);
      const next = await readState();
      if (key) {
        const field = pathFields.find(f => f.key === key);
        const found = next.game?.[key];
        notify(found ? '已自动定位' + field.name + '。' : '暂未找到' + field.name + '，可使用浏览选择。', found ? 'success' : 'info');
      } else notify('目录设置已保存。');
    } catch (error) { showFailure(errorText(error)); }
    finally { saving = false; fields.disabled = !state; save.disabled = !state; save.removeAttribute('aria-busy'); }
  };
  for (const field of pathFields) {
    const row = el('div', 'path-row');
    const head = el('div', 'path-row-head');
    const label = el('label', 'path-label', field.name);
    label.htmlFor = 'path-' + field.key;
    const open = iconButton('打开' + field.name, 'external', () => busy(open, () => api('folder.open', { target: field.target }), showFailure), 'path-open');
    head.append(label, open);
    const controls = el('div', 'path-controls');
    const input = el('input', 'path-input');
    input.id = label.htmlFor;
    input.name = field.key;
    input.type = 'text';
    input.autocomplete = 'off';
    input.spellcheck = false;
    input.placeholder = '自动查找，或输入绝对路径';
    const resolved = el('div', 'path-resolved');
    resolved.id = 'resolved-' + field.key;
    input.setAttribute('aria-describedby', resolved.id);
    const browse = button('浏览', 'folder', 'btn btn-outline', () => busy(browse, async () => {
      const result = await api('folder.pick', { initial: input.value.trim() || state?.game?.[field.key] || '', title: '选择' + field.name });
      if (result?.path) { input.value = result.path; dirty.add(field.key); formResult.replaceChildren(); input.focus(); }
    }, showFailure));
    browse.setAttribute('aria-label', '浏览并选择' + field.name);
    const auto = button('自动定位', 'locate', 'btn btn-soft', () => persist(field.key));
    auto.setAttribute('aria-label', '自动定位' + field.name);
    input.addEventListener('input', () => { dirty.add(field.key); formResult.replaceChildren(); });
    controls.append(input, browse, auto);
    row.append(head, controls, resolved);
    fields.append(row);
    fieldsByKey.set(field.key, { input, resolved, open });
  }
  const formFooter = el('div', 'path-footer');
  formFooter.append(save);
  form.append(fields, formResult, formFooter);
  form.addEventListener('submit', event => { event.preventDefault(); persist(null); });
  directories.append(form);

  const backups = settingsSection('archive', '数据与备份', '备份目录设置、工具与收藏、账号和旅途记录，方便迁移到其他设备。');
  const dataRow = el('div', 'storage-row');
  const dataLabel = el('span', 'storage-label', '数据目录');
  const dataPath = el('code', 'storage-path');
  const openData = button('打开文件夹', 'folder', 'btn btn-outline', () => busy(openData, () => api('folder.open', { target: 'data' })));
  dataRow.append(dataLabel, dataPath, openData);
  const backupResult = el('div', 'backup-result');
  const backupError = message => backupResult.replaceChildren(note(message, 'error'));
  const backupActions = el('div', 'backup-actions');
  const download = button('导出备份', 'download', 'btn btn-primary', () => busy(download, async () => {
    backupResult.replaceChildren(); await exportBackup();
  }, backupError));
  const fileInput = el('input');
  fileInput.type = 'file';
  fileInput.accept = '.json,application/json';
  fileInput.hidden = true;
  const restore = button('恢复备份', 'upload', 'btn btn-outline', () => {
    if (restore.getAttribute('aria-busy') !== 'true') fileInput.click();
  });
  fileInput.addEventListener('change', () => {
    const file = fileInput.files?.[0];
    fileInput.value = '';
    if (!file) return;
    busy(restore, async () => {
      backupResult.replaceChildren();
      let backup;
      try { backup = JSON.parse((await file.text()).replace(/^\uFEFF/, '')); }
      catch { throw new Error('无法读取 JSON 备份，请选择星原序曲导出的文件。'); }
      if (!backup || typeof backup !== 'object' || Array.isArray(backup)) throw new Error('备份内容无效，请选择完整的 JSON 备份。');
      if (!await confirmAction({heading: '恢复这份备份？', subject: file.name, symbol: 'archive', label: '确认恢复',
        detail: '恢复后，当前设备的外观、背景、工具与收藏、目录、账号、旅途记录和游玩时长都会替换为备份中的内容。'})) return;
      await api('backup.import', { backup });
      backgrounds.refresh();
      dirty.clear();
      await readState();
      notify('备份已恢复。');
    }, backupError);
  });
  download.id = 'export-backup';
  backupActions.append(download, restore, fileInput);
  backups.append(dataRow, backupActions, backupResult);

  const wallpaper = settingsSection('shots', '游戏壁纸', '选择静态或动态背景，或跟随当前游戏版本。');
  const choose = button('背景库', 'shots', 'btn btn-primary', () => backgrounds.openLibrary(choose));
  choose.id = 'open-backgrounds-settings';
  choose.setAttribute('aria-haspopup', 'dialog');
  const mediaNote = el('p', 'background-page-note');
  mediaNote.dataset.backgroundNote = '';
  mediaNote.setAttribute('role', 'status');
  mediaNote.hidden = true;
  wallpaper.classList.add('wallpaper-settings');
  wallpaper.append(choose, mediaNote);
  host.append(appearancePanel(), wallpaper, updates.panel(), directories, installationPanel(), backups);
  backgrounds.sync();
  applyAppearance({});
  const sync = () => {
    fields.disabled = !state || saving;
    save.disabled = !state || saving;
    dataPath.textContent = state?.dataDir || '正在读取…';
    for (const field of pathFields) {
      const { input, resolved, open } = fieldsByKey.get(field.key);
      if (!dirty.has(field.key)) input.value = state?.settings?.[field.key] || '';
      const path = state?.game?.[field.key];
      open.disabled = !path;
      resolved.replaceChildren();
      if (path) {
        resolved.classList.add('located');
        resolved.append(icon('check', 13), el('span', '', '当前使用'), el('code', '', path));
      } else {
        resolved.classList.remove('located');
        const detail = state?.game?.issues?.[field.key];
        resolved.append(icon('info', 13), el('span', '', detail || (state ? '尚未定位' + field.name : '正在读取目录…')));
        if (field.key === 'screenshotDir' && state?.game?.screenshotExpectedDir) resolved.append(el('code', '', state.game.screenshotExpectedDir));
      }
    }
    if (state && !saving) focusSettingsTarget();
  };
  updateVisibleState = sync;
  sync();
}

buildChrome();
renderPage(false);
backgrounds.load();
readState().catch(() => {});
window.addEventListener('hashchange', () => {
  for (const dialog of document.querySelectorAll('dialog.viewer-dialog[open], dialog.confirm-dialog[open], dialog.site-dialog[open], dialog.background-library[open], dialog.background-preview[open]')) dialog.close();
  renderPage();
});
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) readState().catch(() => {});
});
window.setInterval(() => {
  if (document.hidden || !state) return;
  if ((state.running && ['home', 'settings'].includes(currentPage)) || Date.now() - lastStateCheck >= 120000) readState().catch(() => {});
}, 15000);
