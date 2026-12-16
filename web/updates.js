import { icon } from './icons.js';

const interval = 30 * 60 * 1000;
const shortInterval = 60 * 1000;
const writing = ['verifying', 'installing', 'recovering'];
const phases = {
  checking: '正在检查版本', planning: '正在计算下载量', downloading: '正在下载', verifying: '正在校验文件',
  pausing: '正在暂停', paused: '下载已暂停', ready: '下载已完成', installing: '正在安装更新',
  installed: '更新已安装', recovery: '安装意外中断', recovering: '正在恢复游戏文件', clearing: '正在清理下载'
};

// Replacing unchanged text nodes on each transfer poll invalidates layout and live regions.
function setText(node, value) {
  if (node.textContent !== value) node.textContent = value;
}

export function createUpdates({api, el, button, notify, errorText, dateTime, sizeText, readState, launch,
  settingsSection, settingsFocus, gamePathFocus, confirmAction}) {
  let state, data = {}, problem = '', pending, timer, render;
  let lastCheck = null, rescan = false, confirming = false;
  const open = () => settingsFocus('#game-updates');
  const launchLock = () => pending?.action === 'install' ? phases.installing :
    (writing.includes(data.phase) || data.phase === 'recovery') ? phases[data.phase] : '';
  const bytes = n => n >= 1024 ** 3 ? (n / 1024 ** 3).toFixed(2) + ' GB' : sizeText(n);
  const progress = () => data.total > 0 ? Math.min(100, Math.floor(100 * data.done / data.total)) + '%' : '';
  const preloaded = () => data.kind === 'preload' && data.phase === 'ready';

  // checkedAt belongs to the long-lived local service. Every new window needs a fresh
  // catalog, but a check or transfer already in progress must be reattached, not restarted.
  function checkIfDue(maxAge = interval) {
    if (state?.offline || pending || confirming || data.busy || data.phase === 'recovery' ||
        !state?.game?.gameExe || !state.game.launcherExe) return;
    if (preloaded() || problem || (data.error && !data.target)) maxAge = Math.min(maxAge, shortInterval);
    if (lastCheck === null || Date.now() - lastCheck >= maxAge) request('check');
  }

  function reopen() {
    if (pending?.action === 'check' || data.phase === 'checking' || confirming || launchLock()) return;
    // A preload can become a live update while its download is still running.
    if (data.busy && data.kind !== 'preload') return;
    lastCheck = null;
    checkIfDue();
  }

  window.addEventListener('online', reopen);
  window.addEventListener('focus', () => checkIfDue(shortInterval));
  document.addEventListener('visibilitychange', () => { if (!document.hidden) reopen(); });
  window.chrome?.webview?.addEventListener('message', ({data}) => {
    if (data === 'window:reopen') reopen();
  });

  // Keep one request chain across routes. A user action can supersede a read-only poll.
  async function request(action, payload = {}) {
    if (pending && pending.action !== 'status') return;
    clearTimeout(timer);
    const job = pending = {action};
    if (['check', 'start', 'install'].includes(action)) lastCheck = Date.now();
    if (action !== 'status') render?.();
    try {
      const next = await api('updates.' + action, payload);
      if (pending !== job) return;
      // Adopt an in-flight check. Do not let an old response suppress the opening check,
      // or let a delayed one overwrite a pause, an installation result or a failure.
      if (next.phase === 'checking' || (data.busy && !next.busy && next.phase !== 'ready')) lastCheck = Date.now();
      data = next;
      problem = '';
      if (action === 'install' || action === 'recover' || writing.includes(data.phase)) rescan = true;
      if (rescan && !data.busy) {
        rescan = false;
        readState(true).catch(() => {});
      }
    } catch (error) {
      if (pending !== job) return;
      problem = errorText(error);
      if (action !== 'status' && action !== 'check') notify(problem, 'error');
    } finally {
      if (pending === job) {
        pending = null;
        if (data.busy) timer = setTimeout(() => request('status'), problem ? 4000 : 800);
        else if (action === 'status' && !problem) checkIfDue();
        render?.();
      }
    }
  }

  function sync(next) {
    const first = !state;
    const changed = ['gameDir', 'launcherDir', 'gameExe', 'launcherExe'].some(key => next.game?.[key] !== state?.game?.[key]);
    const newVersion = next.game?.version !== state?.game?.version && next.game?.version !== data.current;
    const refresh = next.running !== state?.running;
    state = next;
    if (first || ((changed || newVersion) && !writing.includes(data.phase))) {
      pending = null;
      data = {};
      lastCheck = null;
      rescan = false;
      problem = '';
      request('status');
    } else if (refresh && !pending) request('status');
    else checkIfDue();
    render?.();
  }

  function primary() {
    if (!state) return;
    if (data.phase === 'recovery') return ['recover', '恢复游戏文件', 'refresh'];
    if (data.canPause) return ['pause', '暂停', 'pause'];
    if (data.busy) return;
    if (!state.game?.gameExe) return ['gameDir', '定位游戏', 'locate'];
    if (!state.game.launcherExe) return ['launcherDir', '定位官方启动器', 'locate'];
    if (!data.target || !['update', 'preload'].includes(data.kind)) return;
    if (data.kind === 'update' && data.canInstall) return ['install', '安装更新', 'check'];
    if (data.canStart) {
      if (data.phase === 'paused') return ['start', '继续下载', 'play'];
      if (data.phase === 'error') return ['start', '重试下载', 'refresh'];
      return ['start', data.kind === 'preload' ? '预下载' : '更新游戏', 'download'];
    }
  }

  function disabled(action) {
    return Boolean((pending && pending.action !== 'status') || confirming ||
      (state?.running && ['install', 'recover'].includes(action)));
  }

  async function run(action) {
    if (!action || disabled(action)) return;
    if (action === 'gameDir' || action === 'launcherDir') return gamePathFocus(action);
    const {target, kind} = data;
    if (action === 'start') return request('start', {kind, version: target});
    if (action === 'pause') return request('pause');
    const prompts = {
      install: {heading: '安装正式版更新？', subject: '正式版 ' + target, label: '确认安装', symbol: 'download',
        detail: '请先关闭游戏和官方启动器。安装会替换游戏文件，并同步注册表中与该目录匹配的已有游戏版本记录。完成前请勿退出星原序曲。'},
      clear: {heading: '清除已下载的文件？', subject: '下载缓存 ' + bytes(data.cached), label: '确认清除', symbol: 'archive',
        detail: '未安装的文件会被删除，下次更新需要重新下载。已安装的游戏不受影响。'},
      recover: {heading: '恢复中断前的游戏文件？', subject: '上次安装未完成', label: '确认恢复', symbol: 'refresh',
        detail: '请先关闭游戏和官方启动器。恢复完成前请勿退出星原序曲。'}
    };
    const directory = state.game?.gameDir;
    confirming = true;
    try { if (!await confirmAction(prompts[action])) return; }
    finally { confirming = false; render?.(); }
    if (directory !== state.game?.gameDir || target !== data.target || disabled(action) ||
        (action === 'clear' ? !data.canClear : primary()?.[0] !== action)) {
      notify('游戏状态已变化，请重新确认。', 'info');
      return;
    }
    return request(action, action === 'install' ? {version: target} : {});
  }

  function actionButton(className) {
    const control = button(null, null, className, () => run(control.dataset.action));
    const paint = spec => {
      control.toggleAttribute('hidden', !spec);
      if (!spec) return;
      const [action, label, symbol] = spec;
      if (control.dataset.action !== action || control.textContent !== label) {
        control.dataset.action = action;
        control.replaceChildren(icon(symbol, 16), el('span', '', label));
      }
      control.toggleAttribute('disabled', disabled(action));
    };
    return {control, paint};
  }

  function meter() {
    const bar = el('progress', 'update-meter');
    bar.setAttribute('aria-label', '游戏更新进度');
    const paint = () => {
      bar.toggleAttribute('hidden', !['planning', 'downloading', 'verifying', 'pausing', 'paused', 'installing', 'recovering'].includes(data.phase));
      if (!bar.hidden && data.total > 0) {
        if (bar.max !== data.total) bar.max = data.total;
        if (!bar.hasAttribute('value') || bar.value !== data.done) bar.value = data.done;
      } else bar.removeAttribute('value');
    };
    return {bar, paint};
  }

  function checking() {
    return pending?.action === 'check' || data.phase === 'checking' ||
      (pending?.action === 'status' && lastCheck === null && !data.busy && Boolean(state?.game?.launcherExe));
  }

  function homeStatus() {
    if (state?.offline) return '离线模式';
    if (checking()) return '正在检查版本…';
    if (data.kind === 'update') return data.canInstall ? '可安装更新' : '有新版本';
    if (data.kind === 'preload' && data.canStart && data.phase === 'idle') return '可预下载';
    return !data.target && data.current && data.current === data.released && !problem && !data.error ? '已是最新版本' : '游戏已就绪';
  }

  function home(syncPlay, split) {
    checkIfDue(preloaded() ? 0 : shortInterval);
    const version = button('版本管理', null, 'game-version', open);
    const label = version.firstElementChild;
    version.append(icon('chevron', 13));
    version.title = '游戏版本管理';
    const transfer = el('div', 'hero-transfer');
    const detail = button(null, null, 'transfer-detail', open);
    const summary = el('span');
    const action = actionButton('transfer-action');
    const line = meter();
    const detailGroup = el('div', 'transfer-info');
    const status = el('span', 'sr-only');
    status.setAttribute('role', 'status');
    detail.title = '查看版本管理';
    detail.append(summary, icon('chevron', 14));
    detailGroup.append(detail, line.bar);
    transfer.append(detailGroup, action.control, status);
    transfer.hidden = true;
    split.after(transfer);
    render = () => {
      syncPlay();
      const current = data.current || state?.game?.version;
      const issue = problem || data.error;
      let title = current ? '版本 ' + current : '版本管理';
      if (state?.game?.gameExe && !launchLock()) {
        if (!state.game.launcherExe) title += ' · 待定位官方启动器';
        else if (issue && !checking() && !data.target) title += ' · 检查失败';
      }
      if (label.textContent !== title || !version.hasAttribute('aria-label')) {
        label.textContent = title;
        version.setAttribute('aria-label', current ? title + '，游戏版本管理' : '游戏版本管理');
      }
      // Leave the controls in place during a background refresh without offering stale actions.
      if (checking() && data.target) {
        action.control.disabled = true;
        return;
      }
      const spec = primary();
      transfer.toggleAttribute('hidden', !launchLock() && (!data.target || !state?.game?.gameExe || !state.game.launcherExe));
      if (transfer.hidden) return;
      // Keep keyboard order in step with the visible primary action. A preload never displaces Play.
      const update = data.kind === 'update';
      if (transfer.classList.contains('is-update') !== update) {
        transfer.classList.toggle('is-update', update);
        if (update) { transfer.prepend(action.control); split.before(transfer); }
        else { detailGroup.after(action.control); split.after(transfer); }
      }
      const preload = data.kind === 'preload';
      const name = preload ? '预下载' : '正式版';
      const caption = phases[data.phase];
      let text = name;
      if (data.phase === 'ready') text = preload ? '已预下载' : '已下载';
      else if (data.phase === 'paused') text = '已暂停';
      else if (data.phase === 'error') text = '更新异常';
      else if (caption && data.phase !== 'downloading') text = caption;
      else if (preload && spec?.[0] === 'start') text = '新版本';
      else if (!preload && data.phase === 'downloading') text = '下载中';
      line.paint();
      const captionText = [text, data.target].filter(Boolean).join(' ');
      setText(status, captionText);
      const percent = line.bar.hidden ? '' : progress();
      const description = percent ? captionText + ' · ' + percent : captionText;
      if (summary.textContent !== description) {
        summary.textContent = description;
        detail.setAttribute('aria-label', description + '，查看版本管理');
      }
      action.paint(spec);
    };
    render();
    return version;
  }

  function statusText() {
    if (!state) return '正在读取安装状态…';
    if (launchLock()) return launchLock();
    if (state.offline && !data.busy && !data.error) return '离线模式';
    if (!state.game?.gameExe) return '尚未定位游戏';
    if (!state.game.launcherExe) return '尚未定位官方启动器';
    if (checking()) return phases.checking;
    if (problem || data.phase === 'error' || data.error) return '更新遇到问题';
    if (preloaded()) return '预下载已完成';
    if (phases[data.phase]) return phases[data.phase];
    if (data.target) return data.kind === 'preload' ? '新版本可预下载' : '有正式版更新';
    return data.checkedAt && data.released ? '已是最新版本' : '尚未检查版本';
  }

  function hint() {
    if (writing.includes(data.phase)) return '完成前请勿启动游戏或退出星原序曲。';
    if (data.phase === 'recovery') return '请先关闭游戏和官方启动器，再恢复上次安装前的文件。';
    if (state?.offline) return '如需检查更新，请完全退出后去掉 --offline 参数重新启动。';
    if (!state?.game?.gameExe) return '请选择游戏安装目录，保存后会自动检查版本。';
    if (!state.game.launcherExe) return '检查更新需要官方启动器组件。请定位官方启动器目录并保存。';
    if (preloaded()) return '正式版发布后，首页会在自动检查时显示可用的安装或更新操作。';
    if (data.kind === 'preload') return '预下载期间可以正常游玩。正式版发布后，再确认安装。';
    if (data.canInstall || data.phase === 'ready') return '请先关闭游戏和官方启动器，再确认安装更新。';
    if (data.target) return '下载期间可以正常游玩。文件校验完成后，需另行确认安装。';
    if (problem || data.error) return '可稍后重新检查，或使用官方启动器。';
    return '';
  }

  function panel() {
    const section = settingsSection('download', '游戏版本管理', state?.offline ? '本次仅使用本机资源，可清除下载缓存或恢复中断的安装。' :
      '打开星原序曲时自动检查游戏版本。可用的更新和预下载会显示在首页。');
    section.id = 'game-updates';
    section.tabIndex = -1;
    section.setAttribute('aria-label', '游戏版本管理');
    const body = el('div', 'updates-body');
    const versions = el('dl', 'update-versions');
    const values = ['已安装', '正式版', '预下载版'].map(title => {
      const entry = el('div');
      const value = el('dd');
      entry.append(el('dt', '', title), value);
      versions.append(entry);
      return value;
    });
    const row = el('div', 'update-summary');
    const label = el('strong');
    label.setAttribute('role', 'status');
    const checked = el('span');
    row.append(label, checked);
    const line = meter();
    const details = el('div', 'update-stats');
    const amount = el('span'), speed = el('span'), cached = el('span'), space = el('span');
    details.append(amount, speed, cached, space);
    const info = el('p', 'update-hint');
    const issue = el('p', 'notice notice-error');
    issue.setAttribute('role', 'alert');
    const controls = el('div', 'backup-actions');
    const action = actionButton('btn btn-primary');
    const check = button('检查更新', 'refresh', 'btn btn-outline', () => request('check'));
    const clear = button('清除下载缓存', null, 'btn btn-soft', () => run('clear'));
    const official = button('官方启动器', 'external', 'btn btn-soft', () => launch('launcher', official));
    controls.append(action.control, check, clear, official);
    body.append(versions, row, line.bar, details, info, issue, controls);
    section.append(body);
    render = () => {
      const game = state?.game;
      const error = problem || data.error;
      const unknown = error ? '暂不可用' : '待检查';
      setText(values[0], data.current || game?.version || (game?.gameExe ? '版本未知' : '未定位'));
      setText(values[1], data.released || unknown);
      setText(values[2], data.preload || (data.checkedAt && !error ? '暂未开放' : unknown));
      setText(label, statusText());
      setText(checked, data.checkedAt ? '上次检查 ' + dateTime(data.checkedAt) : '');
      line.paint();
      setText(amount, !line.bar.hidden && data.total > 0 ? `${progress()} · ${bytes(data.done)} / ${bytes(data.total)}` : '');
      setText(speed, data.phase === 'downloading' ? bytes(data.speed) + '/s' : '');
      setText(cached, data.cached || data.canClear ? '已缓存 ' + bytes(data.cached) : '');
      setText(space, game?.gameExe && data.free >= 0 ? '可用空间 ' + bytes(data.free) : '');
      setText(info, hint());
      issue.toggleAttribute('hidden', !error);
      if (error) setText(issue, error);
      action.paint(primary());
      check.toggleAttribute('hidden', Boolean(state?.offline || !game?.gameExe || !game.launcherExe || launchLock()));
      check.toggleAttribute('disabled', Boolean(data.busy || disabled('check')));
      clear.toggleAttribute('hidden', !data.canClear || Boolean(launchLock()));
      clear.toggleAttribute('disabled', disabled('clear'));
      official.toggleAttribute('hidden', !game?.launcherExe || Boolean(launchLock()) || Boolean(game?.gameExe && !error));
    };
    render();
    return section;
  }

  return {sync, open, home, homeStatus, panel, launchLock, detach: () => { render = null; }};
}
