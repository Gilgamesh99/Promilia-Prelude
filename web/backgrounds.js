import { icon } from './icons.js';

const mediaRoot = '/api/media/background/';
const assetId = /^(?!\.{1,2}$)[a-z0-9.-]+$/;
const kinds = { image: '静态', video: '动态' };
const isWebsiteArt = item => item.id.startsWith('web.') || item.source.includes('官网');

function catalogue(data) {
  if (!data || !Array.isArray(data.items)) throw new Error('背景目录响应无效，请刷新重试。');
  const items = new Map();
  for (const row of data.items) {
    if (!row || typeof row.id !== 'string' || !assetId.test(row.id) || row.id === 'auto' || items.has(row.id)) continue;
    if ((row.kind !== 'image' && row.kind !== 'video') || row.url !== mediaRoot + row.id) continue;
    items.set(row.id, {id: row.id, title: String(row.title || '游戏壁纸'), source: String(row.source || '游戏资源'),
      kind: row.kind, url: row.url, automatic: row.automatic !== false, revision: typeof row.revision === 'string' ? row.revision : '',
      poster: typeof row.poster === 'string' ? row.poster : ''});
  }
  for (const item of items.values()) {
    const poster = items.get(item.poster.slice(mediaRoot.length));
    if (!poster || poster.kind !== 'image' || poster.url !== item.poster) item.poster = '';
  }
  return {items, selection: typeof data.selection === 'string' && assetId.test(data.selection) ? data.selection : 'auto',
    activeId: data.activeId, folder: typeof data.folder === 'string' ? data.folder : ''};
}

// Older embedded browsers may expose <dialog> without a native modal implementation.
export function showDialog(dialog) {
  if (typeof dialog.showModal === 'function') { dialog.showModal(); return; }
  const shade = document.createElement('div');
  shade.className = 'dialog-shade';
  document.body.append(shade);
  dialog.classList.add('dialog-fallback');
  dialog.setAttribute('role', 'dialog');
  dialog.setAttribute('aria-modal', 'true');
  dialog.setAttribute('open', '');
  dialog.close = value => {
    dialog.returnValue = value || '';
    dialog.removeAttribute('open');
    shade.remove();
    dialog.dispatchEvent(new Event('close'));
  };
  shade.onclick = () => dialog.close();
  dialog.addEventListener('keydown', event => {
    if (event.key === 'Escape') { event.preventDefault(); dialog.close(); }
    if (event.key !== 'Tab') return;
    const stops = Array.from(dialog.querySelectorAll('button:not(:disabled), select:not(:disabled), [href], input:not(:disabled)')).filter(node => node.getClientRects().length);
    const first = stops[0], last = stops[stops.length - 1];
    if (event.shiftKey && document.activeElement === first && last) { event.preventDefault(); last.focus(); }
    if (!event.shiftKey && document.activeElement === last && first) { event.preventDefault(); first.focus(); }
  });
}

export function createBackgrounds({api, el, button, iconButton}) {
  const stage = document.getElementById('wallpaper');
  const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
  let data = catalogue({items: []});
  let hasCatalogue = false;
  let operation = '', request = null, requestError = '';
  let current = null, pending = null, generation = 0;
  let intent = 'auto', autoplayBlocked = false, mediaNote = '';
  const failed = new Set();
  let library = null, redraw = null, preview = null;

  function discard(node) {
    node.onload = node.onerror = node.onloadeddata = node.onplaying = node.onpause = null;
    node.remove();
    if (node.tagName === 'VIDEO') {
      node.pause();
      node.removeAttribute('src');
      node.load();
    } else node.removeAttribute('src');
  }

  function cancelLoad() {
    generation++;
    if (!pending) return;
    clearTimeout(pending.timer);
    discard(pending.node);
    pending = null;
  }

  function display(item, node) {
    const previous = current;
    current = item ? {item, node} : null;
    stage.dataset.activeId = item ? item.id : '';
    stage.dataset.kind = item ? item.kind : 'gradient';
    if (previous && previous.node !== node) {
      const old = previous.node;
      old.onload = old.onerror = old.onpause = old.onplaying = null;
      if (previous.item.kind === 'video') old.pause();
      old.classList.remove('is-current');
      if (motion.matches || !node) discard(old);
      else window.setTimeout(() => discard(old), 300);
    }
    if (node) node.classList.add('is-current');
    sync();
  }

  function showing(item) {
    return current && item && current.item.id === item.id && current.item.kind === item.kind &&
      current.item.url === item.url && current.item.revision === item.revision;
  }

  function playing() {
    return current?.item.kind === 'video' && !current.node.paused;
  }

  function sync() {
    const target = data.items.get(data.activeId);
    const pause = playing() || Boolean(pending?.item.kind === 'video' && intent !== 'pause' && !autoplayBlocked);
    for (const control of document.querySelectorAll('[data-background-play]')) {
      control.hidden = target?.kind !== 'video';
      const label = pause ? '暂停动态背景' : '播放动态背景';
      control.title = label;
      control.setAttribute('aria-label', label);
      control.setAttribute('aria-pressed', String(pause));
      control.classList.toggle('is-playing', pause);
    }
    for (const control of document.querySelectorAll('[data-background-view]')) control.disabled = !current;
    const message = mediaNote || requestError;
    for (const note of document.querySelectorAll('[data-background-note]')) {
      note.hidden = !message;
      note.textContent = message;
    }
    if (preview) preview.querySelector('.preview-title').textContent = current?.item.title || '纯色渐变';
    if (redraw) redraw();
  }

  function reconcile() {
    cancelLoad();
    if (document.hidden) {
      if (current?.item.kind === 'video') current.node.pause();
      if (motion.matches && intent === 'play') intent = 'auto';
      sync();
      return;
    }
    const token = generation;
    const target = data.items.get(data.activeId);
    const allowPlay = intent === 'play' || (intent === 'auto' && !motion.matches && !autoplayBlocked);
    const video = target?.kind === 'video';
    const holdFrame = video && showing(target) && !failed.has(target.id);
    const images = Array.from(data.items.values()).filter(item => item.kind === 'image' && item.automatic);
    // Try the video's own poster first. Bound fallback traffic when a source goes offline.
    const poster = video && data.items.get(target.poster.slice(mediaRoot.length));
    const candidates = new Set();
    if (target && (!video || allowPlay || holdFrame)) candidates.add(target);
    if (poster) candidates.add(poster);
    for (const item of images.filter(row => !isWebsiteArt(row)).concat(images)) {
      if (candidates.size >= 5) break;
      candidates.add(item);
    }
    const choices = Array.from(candidates);
    const pausedNote = autoplayBlocked ? '浏览器已暂停自动播放，可手动播放动态背景。' : '';
    function statusFor(item) {
      if (!target && !item) {
        if (!hasCatalogue) return '';
        if (data.items.size && !Array.from(data.items.values()).some(row => row.automatic)) return '当前仅有手选素材，已使用纯色渐变。';
        return data.items.size ? '可用壁纸未能加载，已使用纯色渐变。' : '暂无可用壁纸，已使用纯色渐变。';
      }
      if (target && failed.has(target.id)) return '所选壁纸加载失败，' + (item ? '已显示静态背景「' + item.title + '」。' : '已使用纯色渐变。');
      if (!item && (!video || failed.size)) return '静态壁纸未能加载，已使用纯色渐变。';
      if (video && !allowPlay) return pausedNote || (!item ? '动态背景已暂停，当前使用纯色渐变。' : '');
      if (!target && item) return '当前壁纸暂不可用，已显示「' + item.title + '」。';
      if (data.selection !== 'auto' && !data.items.has(data.selection)) return '已保存的壁纸暂缺，正在使用可用背景。';
      return '';
    }
    function handlePlayError(error, item, node) {
      if (generation !== token || (current?.node !== node && pending?.node !== node)) return;
      if (error?.name === 'AbortError') return;
      if (error?.name === 'NotAllowedError') { intent = 'auto'; autoplayBlocked = true; }
      else failed.add(item.id);
      reconcile();
    }
    function play(item, node) {
      try {
        const result = node.play();
        if (result && typeof result.catch === 'function') result.catch(error => handlePlayError(error, item, node));
      } catch (error) { handlePlayError(error, item, node); }
    }
    function attempt() {
      if (generation !== token) return;
      let item;
      while (choices.length && !item) {
        const choice = choices.shift();
        if (!failed.has(choice.id)) item = choice;
      }
      mediaNote = statusFor(item);
      if (!item) { display(null, null); return; }
      if (showing(item)) {
        current.item = item;
        if (item.kind === 'video') {
          if (!allowPlay) current.node.pause();
          else if (current.node.paused) play(item, current.node);
        }
        sync();
        return;
      }
      if (current?.item.kind === 'video') current.node.pause();
      const isVideo = item.kind === 'video';
      const node = el(isVideo ? 'video' : 'img', 'wallpaper-media');
      if (isVideo) {
        node.defaultMuted = node.muted = node.loop = node.playsInline = true;
        node.setAttribute('muted', '');
        node.setAttribute('playsinline', '');
        node.setAttribute('webkit-playsinline', '');
        node.disablePictureInPicture = true;
        node.preload = 'auto';
      } else { node.alt = ''; node.decoding = 'async'; }
      function fail() {
        if (current?.node !== node && pending?.node !== node) return;
        failed.add(item.id);
        if (pending?.node !== node) { reconcile(); return; }
        clearTimeout(pending.timer);
        pending = null;
        discard(node);
        attempt();
      }
      function ready() {
        if (generation !== token || pending?.node !== node) return;
        clearTimeout(pending.timer);
        pending = null;
        node.onload = node.onloadeddata = null;
        if (isVideo) { node.onplaying = sync; node.onpause = sync; }
        mediaNote = statusFor(item);
        display(item, node);
      }
      // The host may spend 90 seconds fetching and verifying the first copy of website artwork.
      let timeout = isVideo ? 40000 : 22000;
      if (isWebsiteArt(item)) timeout = 106000;
      pending = {item, node, timer: window.setTimeout(fail, timeout)};
      node.onerror = fail;
      if (isVideo) node.onloadeddata = ready;
      else node.onload = ready;
      stage.append(node);
      // A versioned request prevents the browser from reusing old decoded pixels for this ID.
      node.src = item.revision ? item.url + '?v=' + encodeURIComponent(item.revision) : item.url;
      if (isVideo) play(item, node);
      sync();
    }
    attempt();
  }

  function togglePlay() {
    intent = playing() || pending?.item.kind === 'video' ? 'pause' : 'play';
    autoplayBlocked = false;
    if (intent === 'play') failed.delete(data.activeId);
    reconcile();
  }

  function playbackButton() {
    const control = iconButton('播放动态背景', 'play', togglePlay, 'wallpaper-action wallpaper-play');
    control.dataset.backgroundPlay = '';
    control.hidden = true;
    return control;
  }

  async function update(action = 'backgrounds.list', payload = {}) {
    if (request) {
      // An installation change needs a new catalogue even during initial discovery.
      if (action === 'backgrounds.list' && payload.refresh && operation !== 'refresh') {
        await request;
        return update(action, payload);
      }
      return request;
    }
    operation = action === 'backgrounds.select' ? 'save' : action === 'backgrounds.folder' ? 'folder' : payload.refresh ? 'refresh' : 'load';
    requestError = '';
    request = api(action, payload).then(value => {
      const next = catalogue(value);
      const changed = next.activeId !== data.activeId || next.selection !== data.selection;
      data = next;
      hasCatalogue = true;
      failed.clear();
      if (changed) { intent = 'auto'; autoplayBlocked = false; }
      reconcile();
    }).catch(error => {
      const reason = operation === 'save' ? '背景选择未保存' : operation === 'folder' ? '素材目录未更新' : '背景库读取失败';
      requestError = reason + '：' + (error?.message || '请重试。');
    }).finally(() => { operation = ''; request = null; sync(); });
    sync();
    return request;
  }

  function openPreview(control) {
    if (!current || preview) return;
    const dialog = el('dialog', 'background-preview');
    dialog.setAttribute('aria-label', '游戏主视觉');
    const bar = el('div', 'preview-bar');
    const close = iconButton('关闭大图', 'close', () => dialog.close(), 'wallpaper-action');
    bar.append(el('strong', 'preview-title', current.item.title), playbackButton(), close);
    dialog.append(bar);
    document.body.append(dialog);
    preview = dialog;
    document.body.classList.add('viewing-wallpaper');
    dialog.onclick = event => { if (event.target === dialog) dialog.close(); };
    dialog.addEventListener('close', () => {
      preview = null;
      dialog.remove();
      document.body.classList.remove('viewing-wallpaper');
      if (control.isConnected) control.focus();
    }, {once: true});
    showDialog(dialog);
    sync();
    close.focus();
  }

  function toolsBar() {
    const bar = el('div', 'hero-tools');
    const open = button('背景库', 'shots', 'wallpaper-action wallpaper-library-button', () => openLibrary(open));
    open.id = 'open-backgrounds-home';
    open.setAttribute('aria-haspopup', 'dialog');
    const view = iconButton('查看完整主视觉', 'magnify', () => openPreview(view), 'wallpaper-action hero-enlarge');
    view.dataset.backgroundView = '';
    bar.append(open, playbackButton(), view);
    return bar;
  }

  function openLibrary(opener) {
    if (library) return;
    const dialog = el('dialog', 'background-library');
    library = dialog;
    dialog.setAttribute('aria-labelledby', 'background-library-title');
    const head = el('header', 'background-library-head');
    const title = el('h2', '', '背景库');
    title.id = 'background-library-title';
    const close = iconButton('关闭背景库', 'close', () => dialog.close());
    head.append(title, close);
    const layout = el('div', 'background-layout');
    const aside = el('div', 'background-summary');
    const sample = el('div', 'background-sample');
    const canvas = el('canvas');
    canvas.width = 540; canvas.height = 360;
    canvas.setAttribute('aria-hidden', 'true');
    const caption = el('div', 'background-caption');
    const active = el('strong');
    caption.append(el('small', '', '当前显示'), active);
    sample.append(canvas, caption);
    const saved = el('p', 'background-saved');
    const directory = el('div', 'background-directory');
    const path = el('small', 'background-path');
    const link = button('关联素材目录', 'folder', 'btn btn-outline', () => update('backgrounds.folder'));
    const clear = button('取消关联', null, 'text-button', () => update('backgrounds.folder', {clear: true}));
    directory.append(link, path, clear);
    aside.append(sample, saved, directory);
    const body = el('div', 'background-browser');
    const filters = el('div', 'background-filters');
    const source = el('select', 'background-source');
    source.setAttribute('aria-label', '背景来源');
    const refresh = button('刷新', 'refresh', 'btn btn-outline', () => update('backgrounds.list', {refresh: true}));
    refresh.setAttribute('aria-label', '刷新背景库');
    filters.append(source, refresh);
    const types = el('div', 'background-types');
    types.setAttribute('role', 'group'); types.setAttribute('aria-label', '背景类型');
    const list = el('div', 'background-list');
    const feedback = el('p', 'background-feedback');
    feedback.setAttribute('role', 'status');
    const more = button('显示更多', null, 'btn btn-outline background-more', () => { limit += 30; draw(); });
    let kind = '', limit = 30, previousMedia = null;
    for (const [value, text] of [['', '全部'], ['image', '静态'], ['video', '动态']]) {
      const tab = button(text, null, 'background-type', () => { kind = value; limit = 30; draw(); });
      tab.dataset.kind = value;
      types.append(tab);
    }
    source.onchange = () => { limit = 30; draw(); };
    body.append(filters, types, feedback, list, more);
    layout.append(aside, body);
    dialog.append(head, layout);
    function row(item) {
      const auto = !item;
      const id = auto ? 'auto' : item.id;
      const text = auto ? '自动版本图' : item.title;
      const picked = id === data.selection;
      const shown = !auto && id === current?.item.id;
      const control = button(null, null, 'background-item', () => {
        if (!operation && (!picked || failed.size || requestError)) update('backgrounds.select', {id});
      });
      control.dataset.backgroundId = id;
      control.dataset.active = String(shown);
      control.setAttribute('aria-pressed', String(picked));
      control.setAttribute('aria-busy', String(operation === 'save' && document.activeElement?.dataset.backgroundId === id));
      control.setAttribute('aria-disabled', String(Boolean(operation)));
      const glyph = el('span', 'background-glyph');
      glyph.append(icon(auto ? 'compass' : item.kind === 'video' ? 'play' : 'shots', 20));
      const copy = el('span', 'background-item-copy');
      copy.append(el('strong', '', text), el('small', '', auto ? '跟随当前游戏版本' : item.source + ' · ' + kinds[item.kind]));
      control.append(glyph, copy);
      if (shown) control.append(el('span', 'background-row-state', '显示中'));
      if (picked) {
        const mark = el('span', 'background-check');
        mark.title = '已保存'; mark.append(icon('check', 16), el('span', 'sr-only', '已保存'));
        control.append(mark);
      }
      return control;
    }
    function draw() {
      const items = Array.from(data.items.values());
      const sources = Array.from(new Set(items.map(item => item.source)));
      if (source.options.length !== sources.length + 1 || sources.some((name, i) => source.options[i + 1].value !== name)) {
        const choice = source.value;
        source.replaceChildren(new Option('全部来源', ''));
        for (const name of sources) source.add(new Option(name, name));
        source.value = sources.includes(choice) ? choice : '';
      }
      const selected = data.items.get(data.selection);
      const title = data.selection === 'auto' ? '自动版本图' : selected?.title || '上次选择的素材（暂缺）';
      saved.textContent = hasCatalogue ? '已保存 · ' + title : '';
      active.textContent = current?.item.title || (pending || (!hasCatalogue && operation) ? '正在载入背景…' : '纯色渐变');
      // Copy the resident frame. Opening a list never downloads thumbnails or starts another player.
      if (previousMedia !== current?.node) {
        previousMedia = current?.node;
        canvas.hidden = true;
        if (previousMedia) {
          const w = previousMedia.naturalWidth || previousMedia.videoWidth;
          const h = previousMedia.naturalHeight || previousMedia.videoHeight;
          if (w && h) {
            const scale = Math.max(canvas.width / w, canvas.height / h);
            try {
              canvas.getContext('2d').drawImage(previousMedia, (canvas.width - w * scale) / 2, (canvas.height - h * scale) / 2, w * scale, h * scale);
              canvas.hidden = false;
            } catch { canvas.hidden = true; }
          }
        }
      }
      path.textContent = data.folder;
      path.title = data.folder;
      path.hidden = clear.hidden = !data.folder;
      refresh.disabled = link.disabled = clear.disabled = Boolean(operation);
      for (const tab of types.children) tab.setAttribute('aria-pressed', String(tab.dataset.kind === kind));
      const focusId = document.activeElement?.dataset.backgroundId;
      const filtered = items.filter(item => (!kind || kind === item.kind) && (!source.value || item.source === source.value));
      const rows = [row(null), ...filtered.slice(0, limit).map(row)];
      list.replaceChildren(...rows);
      if (focusId) rows.find(control => control.dataset.backgroundId === focusId)?.focus({preventScroll: true});
      more.hidden = filtered.length <= limit;
      const progress = {save:'正在保存选择…', folder:'正在更新素材目录…', refresh:'正在刷新背景库…', load:'正在读取背景库…'};
      feedback.textContent = progress[operation] || requestError || mediaNote || (pending ? '正在载入背景…' : '');
      feedback.hidden = !feedback.textContent;
      if (!filtered.length && items.length) list.append(el('p', 'background-no-results', '此来源下暂无符合类型的背景。'));
    }
    redraw = draw;
    dialog.addEventListener('click', event => {
      if (event.target !== dialog) return;
      const box = dialog.getBoundingClientRect();
      if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) dialog.close();
    });
    dialog.addEventListener('close', () => {
      redraw = library = null;
      dialog.remove();
      if (opener?.isConnected) opener.focus();
    }, {once: true});
    document.body.append(dialog);
    draw();
    showDialog(dialog);
    close.focus();
  }

  const motionChanged = () => { intent = 'auto'; reconcile(); };
  if (motion.addEventListener) motion.addEventListener('change', motionChanged);
  else motion.addListener(motionChanged);
  document.addEventListener('visibilitychange', reconcile);
  window.addEventListener('online', () => { if (requestError || failed.size) update('backgrounds.list', {refresh:true}); });
  return {openLibrary, toolsBar, sync, load: () => update(), refresh: () => update('backgrounds.list', {refresh: true})};
}
