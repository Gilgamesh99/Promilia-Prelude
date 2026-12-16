import { icon } from './icons.js';

const mediaRoot = '/api/media/background/';
const previewPath = /^\/api\/media\/preview\/[a-z0-9][a-z0-9.-]*(?:\?[^\s#]*)?$/;
const assetId = /^(?!\.{1,2}$)[a-z0-9.-]+$/;
const kinds = { image: '静态', video: '动态' };
const defaultFocus = {x: 50, y: 40};
const clampPercent = number => Math.min(100, Math.max(0, number));

function focusPoint(point, fallback) {
  return {
    x: Number.isFinite(point?.x) ? clampPercent(point.x) : fallback.x,
    y: Number.isFinite(point?.y) ? clampPercent(point.y) : fallback.y
  };
}

function positionFrame(node, point) {
  node.style.setProperty('--cover-focus-x', point.x + '%');
  node.style.setProperty('--cover-focus-y', point.y + '%');
}

// Keep the whole source in its native proportions. CSS crops this still exactly like the resident media.
function copyFrame(source, canvas, maxEdge) {
  const width = source?.naturalWidth || source?.videoWidth || source?.width;
  const height = source?.naturalHeight || source?.videoHeight || source?.height;
  if (!width || !height) return false;
  const scale = Math.min(1, maxEdge / Math.max(width, height));
  const w = Math.max(1, Math.round(width * scale)), h = Math.max(1, Math.round(height * scale));
  if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
  try {
    const context = canvas.getContext('2d');
    context.clearRect(0, 0, w, h);
    context.drawImage(source, 0, 0, w, h);
    return true;
  } catch { return false; }
}
const isWebsiteArt = item => item.id.startsWith('web.') || item.source.includes('官网');

function fileSize(bytes) {
  if (!Number.isSafeInteger(bytes) || bytes < 0) return '';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let size = bytes, unit = 0;
  while (size >= 1000 && unit < units.length - 1) { size /= 1000; unit++; }
  return Number(size.toFixed(1)) + ' ' + units[unit];
}

function catalogue(data) {
  if (!data || !Array.isArray(data.items)) throw new Error('背景目录响应无效，请刷新重试。');
  const items = new Map();
  for (const row of data.items) {
    if (!row || typeof row.id !== 'string' || !assetId.test(row.id) || row.id === 'auto' || items.has(row.id)) continue;
    if ((row.kind !== 'image' && row.kind !== 'video') || row.url !== mediaRoot + row.id) continue;
    const defaults = focusPoint(row.defaultFocus, defaultFocus);
    items.set(row.id, {id: row.id, focus: focusPoint(row.focus, defaults), defaultFocus: defaults, title: String(row.title || '游戏壁纸'), source: String(row.source || '游戏资源'),
      kind: row.kind, url: row.url, automatic: row.automatic !== false, revision: typeof row.revision === 'string' ? row.revision : '',
      poster: typeof row.poster === 'string' ? row.poster : '',
      previewUrl: typeof row.previewUrl === 'string' && previewPath.test(row.previewUrl) ? row.previewUrl : '',
      cached: row.cached, bytes: Number.isSafeInteger(row.bytes) && row.bytes >= 0 ? row.bytes : null});
  }
  for (const item of items.values()) {
    const poster = items.get(item.poster.slice(mediaRoot.length));
    if (!poster || poster.kind !== 'image' || poster.url !== item.poster) item.poster = '';
  }
  return {items, selection: typeof data.selection === 'string' && assetId.test(data.selection) ? data.selection : 'auto',
    activeId: data.activeId, folder: typeof data.folder === 'string' ? data.folder : ''};
}

// Measure the real cover, including its rail/viewport breakpoints. On other routes the same .hero
// rules run inside a clipped ruler occupying the width the home cover would have at that moment.
function coverGuide(sample, stage, el) {
  const guide = el('div', 'framing-guide');
  guide.setAttribute('aria-hidden', 'true');
  const title = el('span', 'framing-safe-title');
  const name = document.createTextNode('蓝色星原');
  const subtitle = el('span', 'framing-safe-subtitle');
  title.append(name, subtitle);
  guide.append(title);
  const rail = el('span', 'framing-rail', '导航');
  rail.title = '导航覆盖范围';
  rail.hidden = true;
  sample.append(guide, rail);
  let ruler = null, scheduled = 0, closed = false;

  function measureHero() {
    const live = document.querySelector('#home-stage > .hero');
    if (live) {
      ruler?.remove();
      ruler = null;
      return live;
    }
    if (!ruler) {
      ruler = el('div', 'framing-ruler');
      ruler.setAttribute('aria-hidden', 'true');
      ruler.inert = true;
      const hero = el('div', 'hero framing-hero');
      const tools = el('div', 'hero-tools');
      tools.append(el('span', 'wallpaper-action'));
      const content = el('div', 'hero-content'), heading = el('div', 'hero-heading');
      const title = el('div', 'game-title', '蓝色星原');
      title.append(el('span', 'game-subtitle', '：旅谣'));
      heading.append(el('div', 'game-wordmark', 'Azur Promilia'), title, el('div', 'game-status', '游戏就绪'));
      const actions = el('div', 'hero-actions'), split = el('div', 'launch-split');
      split.append(el('span', 'hero-play', '启动游戏'), el('span', 'launch-options'));
      actions.append(split);
      content.append(heading, actions);
      hero.append(el('div', 'wallpaper framing-aperture'), tools, content);
      ruler.append(hero);
      stage.parentElement.append(ruler);
    }
    return ruler.firstElementChild;
  }

  function measure() {
    scheduled = 0;
    if (closed || !sample.getClientRects().length || document.body.classList.contains('viewing-wallpaper')) return;
    const hero = measureHero();
    const box = (ruler ? hero.querySelector('.framing-aperture') : stage).getBoundingClientRect();
    const content = hero.getBoundingClientRect();
    const width = sample.getBoundingClientRect().width;
    if (!box.width || !box.height || !width) return;
    sample.style.aspectRatio = box.width + ' / ' + box.height;
    sample.style.background = getComputedStyle(stage).background;
    const overlap = Math.max(0, content.left - box.left);
    const offset = overlap / box.width * 100 + '%';
    rail.hidden = overlap < 1;
    rail.style.width = guide.style.left = offset;
    guide.style.width = content.width + 'px';
    guide.style.height = content.height + 'px';
    guide.style.transform = 'scale(' + width / box.width + ')';
    const mask = getComputedStyle(hero, '::before');
    guide.style.background = mask.display === 'none' ? 'none' : mask.background;
    const actualTitle = hero.querySelector('.game-title');
    title.hidden = !actualTitle;
    if (actualTitle) {
      const rect = actualTitle.getBoundingClientRect(), style = getComputedStyle(actualTitle);
      title.style.left = rect.left - content.left + 'px';
      title.style.top = rect.top - content.top + 'px';
      title.style.width = rect.width + 'px';
      title.style.font = style.font;
      title.style.letterSpacing = style.letterSpacing;
      title.style.color = style.color;
      title.style.textShadow = style.textShadow;
      name.textContent = actualTitle.firstChild?.textContent || '';
      const sub = actualTitle.querySelector('.game-subtitle');
      subtitle.textContent = sub?.textContent || '';
      if (sub) {
        const subStyle = getComputedStyle(sub);
        subtitle.style.font = subStyle.font;
        subtitle.style.letterSpacing = subStyle.letterSpacing;
      }
    }
  }

  function schedule() {
    if (!closed && !scheduled) scheduled = requestAnimationFrame(measure);
  }
  const resize = window.ResizeObserver ? new ResizeObserver(schedule) : null;
  resize?.observe(stage.parentElement);
  resize?.observe(sample);
  const changes = new MutationObserver(schedule);
  changes.observe(document.documentElement, {attributes: true, attributeFilter: ['data-theme', 'data-rail', 'data-effective-material']});
  changes.observe(document.body, {attributes: true, attributeFilter: ['data-page']});
  const host = document.getElementById('home-stage');
  if (host) changes.observe(host, {childList: true, subtree: true, attributes: true, attributeFilter: ['class', 'hidden']});
  window.addEventListener('resize', schedule);
  document.fonts?.ready.then(schedule);
  document.fonts?.addEventListener('loadingdone', schedule);
  schedule();
  return {schedule, close() {
    closed = true;
    resize?.disconnect();
    changes.disconnect();
    window.removeEventListener('resize', schedule);
    document.fonts?.removeEventListener('loadingdone', schedule);
    cancelAnimationFrame(scheduled);
    ruler?.remove();
  }};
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
    if (!dialog.hasAttribute('open')) return;
    dialog.returnValue = value || '';
    dialog.removeAttribute('open');
    shade.remove();
    dialog.dispatchEvent(new Event('close'));
  };
  shade.onclick = () => dialog.close();
  dialog.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !event.isComposing) { event.preventDefault(); dialog.close(); }
    if (event.key !== 'Tab') return;
    const stops = Array.from(dialog.querySelectorAll('button:not(:disabled), select:not(:disabled), [href], input:not(:disabled), textarea:not(:disabled)'))
      .filter(node => node.tabIndex >= 0 && node.getClientRects().length);
    const first = stops[0], last = stops[stops.length - 1];
    if (event.shiftKey && document.activeElement === first && last) { event.preventDefault(); last.focus(); }
    if (!event.shiftKey && document.activeElement === last && first) { event.preventDefault(); first.focus(); }
  });
}

export function createBackgrounds({api, el, button, iconButton}) {
  const stage = document.getElementById('wallpaper');
  const ambient = document.getElementById('ambient-art');
  const scene = ambient?.parentElement;
  const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
  let data = catalogue({items: []});
  let hasCatalogue = false;
  let operation = '', request = null, requestError = null, savingId = '';
  let current = null, pending = null, generation = 0;
  let handoff = null;
  let paletteTimer = 0, lastPaletteColor;
  let intent = 'auto', autoplayBlocked = false, mediaNote = '';
  const failed = new Set();
  const previewRequests = new Map();
  let library = null, redraw = null, preview = null;

  function discard(node) {
    node.onload = node.onerror = node.onloadeddata = node.onplaying = node.onpause = node.onseeked = node.ontimeupdate = null;
    node.remove();
    if (node.tagName === 'VIDEO') {
      node.pause();
      node.removeAttribute('src');
      node.load();
    } else if (node.tagName === 'CANVAS') { node.width = 0; node.height = 0; }
    else node.removeAttribute('src');
  }

  function stopHandoff() {
    if (!handoff) return;
    clearTimeout(handoff.timer);
    handoff.layer.remove();
    discard(handoff.still);
    handoff = null;
  }

  function freezeCurrent() {
    if (!current || current.node.tagName === 'CANVAS') return;
    const still = el('canvas', 'wallpaper-media is-current');
    if (!copyFrame(current.node, still, 1600)) {
      display(null, null);
      return;
    }
    positionFrame(still, current.focus);
    const previous = current.node;
    current.node = still;
    if (previous.tagName === 'VIDEO') paintScene(still);
    stage.replaceChildren(still);
    discard(previous);
  }

  function frameOwner(item) {
    const active = data.items.get(data.activeId);
    return active?.kind === 'video' && active.poster === item.url ? active : data.items.get(item.id) || item;
  }

  function setResidentFocus() {
    const owner = frameOwner(current.item);
    current.ownerId = owner.id;
    current.ownerRevision = owner.revision;
    const changed = current.focus && (current.focus.x !== owner.focus.x || current.focus.y !== owner.focus.y);
    current.focus = owner.focus;
    positionFrame(current.node, owner.focus);
    if (scene) positionFrame(scene, owner.focus);
    if (changed) notifyScenePalette();
  }

  function cancelLoad() {
    generation++;
    if (!pending) return;
    clearTimeout(pending.timer);
    discard(pending.node);
    pending = null;
  }

  function paintScene(frame) {
    if (!ambient) return false;
    if (frame && copyFrame(frame, ambient, 320)) {
      scene.dataset.ready = 'true';
      if (frame.tagName === 'VIDEO') {
        current.sceneTime = frame.currentTime;
        current.sceneStamp = performance.now();
      }
      return true;
    }
    delete scene.dataset.ready;
    ambient.width = ambient.height = 1;
    return false;
  }

  function refreshVideoScene(node, periodic = false) {
    if (node !== current?.node || node?.tagName !== 'VIDEO' || node.readyState < 2 || node.seeking || document.hidden || preview) return;
    if (periodic && (node.paused || motion.matches || document.documentElement.dataset.effectiveMaterial !== 'glass' ||
        performance.now() - current.sceneStamp < 3000)) return;
    if (node.currentTime !== current.sceneTime) paintScene(node);
  }

  // Sample the visible upper-left of the cover for the native caption. The full, untinted frame remains on the canvas.
  function notifyScenePalette() {
    let color = null;
    if (scene?.hasAttribute('data-ready') && current) {
      const cover = document.body.dataset.page === 'home' && !preview ? stage.getBoundingClientRect() : null;
      const width = cover?.width || document.documentElement.clientWidth;
      const height = cover?.height || document.documentElement.clientHeight;
      const scale = Math.max(width / ambient.width, height / ambient.height);
      if (scale > 0) {
        const visibleWidth = width / scale, visibleHeight = height / scale;
        const left = Math.round((ambient.width - visibleWidth) * current.focus.x / 100);
        const top = Math.round((ambient.height - visibleHeight) * current.focus.y / 100);
        const sampleWidth = Math.max(1, Math.round(visibleWidth * .32));
        const sampleHeight = Math.max(1, Math.round(visibleHeight * .30));
        const area = [left, top, sampleWidth, sampleHeight].join(',');
        if (current.paletteArea === area) return;
        current.paletteArea = area;
        try {
          const pixels = ambient.getContext('2d').getImageData(left, top, sampleWidth, sampleHeight).data;
          let red = 0, green = 0, blue = 0, alpha = 0;
          for (let i = 0; i < pixels.length; i += 4) {
            const weight = pixels[i + 3];
            red += pixels[i] * weight; green += pixels[i + 1] * weight; blue += pixels[i + 2] * weight; alpha += weight;
          }
          if (alpha) color = {r: Math.round(red / alpha), g: Math.round(green / alpha), b: Math.round(blue / alpha)};
        } catch { /* A frame without readable pixels uses the theme caption. */ }
      }
    }
    if (color === null ? lastPaletteColor === null :
        lastPaletteColor && color.r === lastPaletteColor.r && color.g === lastPaletteColor.g && color.b === lastPaletteColor.b) return;
    lastPaletteColor = color;
    window.dispatchEvent(new CustomEvent('prelude:scene-palette', {detail: color}));
  }

  function scheduleScenePalette() {
    clearTimeout(paletteTimer);
    if (current && !preview && !document.hidden) paletteTimer = window.setTimeout(notifyScenePalette, 160);
  }

  function sceneHue(frame) {
    if (!frame) return null;
    // One small read of the decoded, same-origin frame. Use the dominant hue so opposing colors do not average to grey.
    const sample = el('canvas');
    sample.width = 16; sample.height = 9;
    let pixels;
    try {
      const context = sample.getContext('2d', {willReadFrequently: true});
      context.drawImage(frame, 0, 0, sample.width, sample.height);
      pixels = context.getImageData(0, 0, sample.width, sample.height).data;
    } catch { return null; }
    const buckets = Array.from({length: 12}, () => ({weight: 0, hueSum: 0}));
    let visible = 0, colored = 0;
    for (let i = 0; i < pixels.length; i += 4) {
      if (pixels[i + 3] < 224) continue;
      visible++;
      const r = pixels[i], g = pixels[i + 1], b = pixels[i + 2];
      const high = Math.max(r, g, b), low = Math.min(r, g, b), chroma = high - low;
      if (high + low < 62 || high + low > 450 || chroma < 24) continue;
      colored++;
      let sector;
      if (high === r) sector = (g - b) / chroma;
      else if (high === g) sector = (b - r) / chroma + 2;
      else sector = (r - g) / chroma + 4;
      const hue = (sector * 60 + 360) % 360;
      const bucket = buckets[Math.floor(hue / 30)];
      const weight = Math.min(chroma, 96);
      bucket.weight += weight;
      bucket.hueSum += hue * weight;
    }
    if (colored < Math.max(5, visible * .18)) return null;
    const dominant = buckets.reduce((best, bucket) => bucket.weight > best.weight ? bucket : best);
    return Math.round(dominant.hueSum / dominant.weight) % 360;
  }

  function display(item, node) {
    const previous = current;
    stopHandoff();
    current = item ? {item, node} : null;
    if (current) setResidentFocus();
    else if (scene) positionFrame(scene, defaultFocus);
    const hue = sceneHue(paintScene(node) ? ambient : node);
    const palette = document.documentElement.style;
    if (hue === null) {
      palette.removeProperty('--scene-accent');
      palette.removeProperty('--scene-tint');
    } else {
      palette.setProperty('--scene-accent', 'hsl(' + hue + ', 44%, 77%)');
      palette.setProperty('--scene-tint', 'hsl(' + hue + ', 23%, 16%)');
    }
    stage.dataset.activeId = item ? item.id : '';
    stage.dataset.kind = item ? item.kind : 'gradient';
    if (node) node.classList.add('is-current');
    if (node) stage.replaceChildren(node);
    else stage.replaceChildren();
    notifyScenePalette();
    if (node && previous?.node.tagName === 'CANVAS' && !motion.matches && !document.hidden) {
      // Only a bounded raster overlaps the newly decoded artwork. The media element stays in its permanent stage.
      const layer = el('div', 'wallpaper wallpaper-handoff');
      layer.setAttribute('aria-hidden', 'true');
      previous.node.style.background = getComputedStyle(stage).background;
      layer.append(previous.node);
      stage.after(layer);
      handoff = {layer, still: previous.node, timer: window.setTimeout(stopHandoff, 260)};
      layer.addEventListener('animationend', () => { if (handoff?.layer === layer) stopHandoff(); }, {once: true});
    } else if (previous && previous.node !== node) discard(previous.node);
    sync();
  }

  function showing(item) {
    return current && current.node.tagName !== 'CANVAS' && item && current.item.id === item.id && current.item.kind === item.kind &&
      current.item.url === item.url && current.item.revision === item.revision;
  }

  function playing() {
    return current?.node.tagName === 'VIDEO' && current.item.id === data.activeId && !current.node.paused;
  }

  // The glass workspace uses periodic frames even when the full-size cover is off screen.
  function videoVisible() {
    return !document.hidden && (library || preview || document.body.dataset.page === 'home' ||
      document.documentElement.dataset.effectiveMaterial === 'glass');
  }

  function syncPlayback() {
    if (current?.node.tagName !== 'VIDEO' || pending) return;
    if (!videoVisible()) current.node.pause();
    else if (current.node.paused && intent !== 'pause') reconcile();
  }

  function setText(node, text) {
    if (node.textContent !== text) node.textContent = text;
  }

  function showMessage(node, text, error = false) {
    node.hidden = !text;
    node.dataset.tone = error ? 'error' : 'info';
    setText(node, text);
  }

  function mediaStatus() {
    return mediaNote || (pending ? '正在载入「' + pending.item.title + '」…' : '');
  }

  function sync() {
    const focused = document.activeElement;
    const target = data.items.get(data.activeId);
    const pause = playing() || Boolean(pending?.item.kind === 'video' && intent !== 'pause' && !autoplayBlocked);
    for (const control of document.querySelectorAll('[data-background-play]')) {
      control.hidden = target?.kind !== 'video';
      const label = pause ? '暂停动态背景' : '播放动态背景';
      control.title = label;
      control.setAttribute('aria-label', label);
      control.classList.toggle('is-playing', pause);
    }
    for (const control of document.querySelectorAll('[data-background-view]')) control.disabled = !current;
    const artName = document.getElementById('home-art-name');
    if (artName) {
      setText(artName, current?.item.title || '');
      artName.hidden = !current;
      artName.parentElement.title = current ? '背景库 · ' + current.item.title : '背景库';
    }
    for (const note of document.querySelectorAll('[data-background-note]')) {
      const error = requestError?.operation === 'frame' ? null : requestError;
      showMessage(note, error?.message || mediaNote, Boolean(error || failed.has(data.activeId)));
    }
    if (preview) {
      setText(preview.querySelector('.preview-title'), current?.item.title || '纯色渐变');
      showMessage(preview.querySelector('.preview-note'), mediaStatus(), failed.has(data.activeId));
    }
    if (redraw) redraw();
    if (focused?.matches('[data-background-play], [data-background-view]') && (focused.hidden || focused.disabled)) {
      const next = focused.parentElement?.querySelector('button:not([hidden]):not(:disabled)') || library?.querySelector('.background-library-head button');
      next?.focus({preventScroll: true});
    }
  }

  function reconcile() {
    cancelLoad();
    if (motion.matches || document.hidden) stopHandoff();
    if (document.hidden) {
      if (current?.node.tagName === 'VIDEO') current.node.pause();
      if (motion.matches && intent === 'play') intent = 'auto';
      sync();
      return;
    }
    const token = generation;
    const target = data.items.get(data.activeId);
    const allowPlay = intent === 'play' || (intent === 'auto' && !motion.matches && !autoplayBlocked);
    if (!allowPlay && current?.node.tagName === 'VIDEO') current.node.pause();
    const video = target?.kind === 'video';
    const holdFrame = video && showing(target) && !failed.has(target.id);
    const available = item => !isWebsiteArt(item) || item.cached === true || Boolean(item.previewUrl);
    const images = Array.from(data.items.values()).filter(item => item.kind === 'image' && item.automatic && available(item));
    // Only the chosen original, or its poster when motion is paused, may fetch an uncached remote file.
    const poster = video && data.items.get(target.poster.slice(mediaRoot.length));
    const candidates = new Set();
    if (target && (!video || allowPlay || holdFrame)) candidates.add(target);
    if (poster && (!allowPlay || available(poster))) candidates.add(poster);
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
      if (!videoVisible()) return;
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
        setResidentFocus();
        if (item.kind === 'video') {
          if (!allowPlay) current.node.pause();
          else if (current.node.paused) play(item, current.node);
        }
        sync();
        return;
      }
      mediaNote = target && failed.has(target.id) ? '所选壁纸加载失败，正在载入备用背景…' : '';
      freezeCurrent();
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
        if (isVideo) {
          node.ontimeupdate = () => refreshVideoScene(node, true);
          node.onseeked = node.onpause = () => { refreshVideoScene(node); sync(); };
          node.onplaying = sync;
        }
        mediaNote = statusFor(item);
        display(item, node);
        if (isVideo) play(item, node);
        if (item.cached === false && isWebsiteArt(item)) {
          // The selection response predates the download. Read its new thumbnail without blocking another choice.
          item.cached = true;
          refreshThumbnails().catch(() => {});
        }
      }
      // The host may spend 90 seconds fetching and verifying the first copy of website artwork.
      let timeout = isVideo ? 40000 : 22000;
      if (isWebsiteArt(item)) timeout = 106000;
      pending = {item, node, timer: window.setTimeout(fail, timeout)};
      node.onerror = fail;
      if (isVideo) node.onloadeddata = ready;
      else node.onload = () => node.decode ? node.decode().then(ready, fail) : ready();
      // A versioned request prevents the browser from reusing old decoded pixels for this ID.
      node.src = item.revision ? item.url + '?v=' + encodeURIComponent(item.revision) : item.url;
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
    operation = {'backgrounds.select': 'save', 'backgrounds.folder': 'folder', 'backgrounds.frame': 'frame'}[action] || (payload.refresh ? 'refresh' : 'load');
    savingId = payload.id || '';
    const origin = library;
    requestError = null;
    request = api(action, payload).then(value => {
      const next = catalogue(value);
      const changed = next.activeId !== data.activeId || next.selection !== data.selection;
      const before = data.items.get(data.activeId), after = next.items.get(next.activeId);
      data = next;
      hasCatalogue = true;
      if (operation === 'frame' && !changed && before && after && before.revision === after.revision && before.poster === after.poster && before.kind === after.kind) {
        // Saving a crop must not restart a download, retry failed originals or rewind a playing video.
        if (current?.ownerId === after.id && current.ownerRevision === after.revision) setResidentFocus();
        return true;
      }
      failed.clear();
      if (changed) { intent = 'auto'; autoplayBlocked = false; }
      reconcile();
      return true;
    }).catch(error => {
      if (operation === 'frame' && library !== origin) return false;
      const reason = {save: '背景选择未保存', frame: '封面取景未保存', folder: '素材目录未更新'}[operation] || '背景库读取失败';
      requestError = {operation, id: savingId, message: reason + '：' + (error?.message || '请重试。')};
      return false;
    }).finally(() => { operation = savingId = ''; request = null; sync(); });
    sync();
    return request;
  }

  async function refreshThumbnails() {
    const next = catalogue(await api('backgrounds.list', {}));
    // Merge availability only. A concurrent choice may already have changed the resident frame.
    for (const [id, item] of data.items) {
      const fresh = next.items.get(id);
      if (!fresh || item.revision !== fresh.revision) continue;
      if (fresh.cached === true) item.cached = true;
      if (fresh.previewUrl) item.previewUrl = fresh.previewUrl;
    }
    sync();
  }

  function cachePreview(id) {
    if (!previewRequests.has(id)) {
      const work = api('backgrounds.cache', {id}).then(refreshThumbnails).finally(() => previewRequests.delete(id));
      previewRequests.set(id, work);
    }
    return previewRequests.get(id);
  }

  function restoreFocus(control, fallback) {
    const target = control?.isConnected ? control : control?.id && document.getElementById(control.id);
    if (target && !target.disabled && target.getClientRects().length) target.focus({preventScroll: true});
    else fallback?.focus({preventScroll: true});
  }

  function openPreview(control) {
    if (!current || preview) return;
    const dialog = el('dialog', 'background-preview');
    dialog.setAttribute('aria-label', '游戏主视觉');
    const bar = el('div', 'preview-bar');
    const close = iconButton('关闭大图', 'close', () => dialog.close(), 'wallpaper-action');
    const note = el('p', 'hero-media-note preview-note');
    note.setAttribute('role', 'status');
    bar.append(el('strong', 'preview-title', current.item.title), playbackButton(), close);
    dialog.append(bar, note);
    document.body.append(dialog);
    preview = dialog;
    const parent = control.closest('.background-library');
    if (parent) parent.hidden = true;
    document.body.classList.add('viewing-wallpaper');
    dialog.onclick = event => { if (event.target === dialog) dialog.close(); };
    dialog.addEventListener('close', () => {
      preview = null;
      dialog.remove();
      document.body.classList.remove('viewing-wallpaper');
      if (parent) parent.hidden = false;
      refreshVideoScene(current?.node);
      syncPlayback();
      sync();
      const fallback = parent?.querySelector('.background-library-head button') || document.getElementById('open-backgrounds-home');
      restoreFocus(control, fallback);
    }, {once: true});
    showDialog(dialog);
    sync();
    close.focus();
  }

  function previewButton(extra = '') {
    const view = iconButton('查看完整主视觉', 'magnify', () => openPreview(view), ('wallpaper-action ' + extra).trim());
    view.dataset.backgroundView = '';
    view.setAttribute('aria-haspopup', 'dialog');
    view.disabled = !current;
    return view;
  }

  function toolsBar() {
    const bar = el('div', 'hero-tools');
    bar.setAttribute('role', 'group');
    bar.setAttribute('aria-label', '背景工具');
    const open = button('背景库', 'shots', 'wallpaper-action wallpaper-library-button', () => openLibrary(open));
    open.id = 'open-backgrounds-home';
    open.setAttribute('aria-haspopup', 'dialog');
    open.setAttribute('aria-label', '背景库');
    const name = el('span', 'hero-art-name', current?.item.title || '');
    name.id = 'home-art-name';
    name.hidden = !current;
    open.append(name);
    open.setAttribute('aria-describedby', name.id);
    const view = previewButton('hero-enlarge');
    view.id = 'view-background-home';
    bar.append(open, playbackButton(), view);
    return bar;
  }

  function framingPanel() {
    const panel = el('section', 'framing-panel');
    const head = el('div', 'framing-heading');
    const label = el('h3', '', '封面取景');
    label.id = 'framing-title';
    panel.setAttribute('aria-labelledby', label.id);
    const tools = el('div', 'background-sample-tools');
    tools.append(playbackButton(), previewButton());
    head.append(label, tools);
    const sample = el('div', 'background-sample framing-sample');
    const canvas = el('canvas');
    const thumb = el('img', 'framing-thumbnail');
    canvas.hidden = thumb.hidden = true;
    canvas.setAttribute('aria-hidden', 'true');
    thumb.alt = ''; thumb.decoding = 'async';
    const empty = el('span', 'framing-empty');
    sample.append(thumb, canvas);
    const guide = coverGuide(sample, stage, el);
    const marker = el('span', 'framing-marker');
    marker.setAttribute('aria-hidden', 'true');
    marker.hidden = true;
    sample.append(empty, marker);
    const caption = el('div', 'framing-caption');
    const active = el('strong');
    const edit = button('调整取景', 'locate', 'text-button framing-edit', begin);
    caption.append(active, edit);
    const controls = el('div', 'framing-controls');
    controls.id = 'framing-controls';
    controls.hidden = true;
    edit.setAttribute('aria-controls', controls.id);
    const sliders = {};
    for (const [axis, name] of [['x', '横向焦点'], ['y', '纵向焦点']]) {
      const line = el('div', 'framing-axis');
      const label = el('label', '', name), input = el('input'), value = el('span', 'framing-value');
      input.type = 'range'; input.min = '0'; input.max = '100'; input.step = '1';
      input.id = 'framing-' + axis;
      label.htmlFor = input.id;
      value.setAttribute('aria-hidden', 'true');
      input.oninput = () => {
        if (!draft || operation) return;
        draft[axis] = Number(input.value); draft.reset = false;
        paint();
      };
      line.append(label, input, value);
      sliders[axis] = {input, value};
      controls.append(line);
    }
    const reset = button('还原默认', null, 'text-button', () => {
      if (!draft || operation) return;
      Object.assign(draft, framedItem.defaultFocus, {reset: true});
      paint();
    });
    const cancel = button('取消', null, 'btn btn-outline', () => { if (!operation) finish(); });
    const apply = button('应用取景', null, 'btn btn-primary', async () => {
      if (!draft || operation) return;
      const saving = draft;
      const payload = saving.reset ? {id: saving.id, reset: true} : {id: saving.id, x: saving.x, y: saving.y};
      if (await update('backgrounds.frame', payload) && draft === saving && panel.isConnected) finish();
    });
    const commands = el('div', 'framing-commands');
    commands.append(reset, cancel, apply);
    controls.append(commands);
    panel.append(head, sample, caption, controls);

    let framedItem = null, draft = null, selection = '', pointer = null;
    let sourceNode = null, pausedAt = -1, callback = 0, previewUrl = '';

    function paint() {
      const point = draft || framedItem?.focus || defaultFocus;
      positionFrame(sample, point);
      controls.hidden = marker.hidden = !draft;
      sample.classList.toggle('is-editing', Boolean(draft));
      edit.hidden = Boolean(draft) || !framedItem;
      edit.disabled = Boolean(operation);
      const busy = Boolean(operation);
      for (const axis of ['x', 'y']) {
        const {input, value} = sliders[axis];
        input.value = String(point[axis]);
        input.setAttribute('aria-valuetext', point[axis] + '%');
        input.disabled = busy;
        setText(value, point[axis] + '%');
      }
      apply.disabled = busy || !draft || (!draft.reset && draft.x === framedItem.focus.x && draft.y === framedItem.focus.y);
      reset.disabled = cancel.disabled = busy;
    }
    function begin() {
      if (!framedItem || operation) return;
      draft = {id: framedItem.id, ...framedItem.focus, reset: false};
      paint();
      sliders.x.input.focus({preventScroll: true});
    }
    function finish() {
      draft = null;
      if (requestError?.operation === 'frame') requestError = null;
      sync();
      edit.focus({preventScroll: true});
    }
    function pointAt(event) {
      const box = sample.getBoundingClientRect();
      if (!box.width || !box.height) return;
      draft.x = clampPercent(Math.round((event.clientX - box.left) / box.width * 100));
      draft.y = clampPercent(Math.round((event.clientY - box.top) / box.height * 100));
      draft.reset = false;
      paint();
    }
    sample.onpointerdown = event => {
      if (!draft || operation || !event.isPrimary || event.button !== 0) return;
      pointer = event.pointerId;
      sample.setPointerCapture(pointer);
      pointAt(event);
    };
    sample.onpointermove = event => { if (draft && !operation && pointer === event.pointerId) pointAt(event); };
    sample.onpointerup = sample.onpointercancel = sample.onlostpointercapture = () => { pointer = null; };

    function stopCopy() {
      if (callback) sourceNode?.cancelVideoFrameCallback?.(callback);
      callback = 0;
    }
    function copyPlayingFrame(now) {
      callback = 0;
      if (!sourceNode || sourceNode !== current?.node || sourceNode.paused || document.hidden || preview) return;
      // Follow the single playing decoder at thumbnail resolution, only while the library is visible.
      if (now - lastCopy >= 100) { canvas.hidden = !copyFrame(sourceNode, canvas, 840); lastCopy = now; }
      callback = sourceNode.requestVideoFrameCallback(copyPlayingFrame);
    }
    let lastCopy = 0;
    thumb.onerror = () => { thumb.hidden = true; showEmpty(); };
    thumb.onload = () => { thumb.hidden = false; showEmpty(); };
    function showEmpty() {
      const hasArt = !canvas.hidden || (!thumb.hidden && thumb.complete && thumb.naturalWidth > 0);
      showMessage(empty, hasArt ? '' : pending ? '正在载入画面…' : framedItem ? '暂无预览' : '纯色渐变');
      sample.classList.toggle('has-art', hasArt);
    }
    function draw() {
      const target = data.items.get(data.activeId);
      // A failed or pending choice must never let a draft, thumbnail or still from another ID slip in.
      if (framedItem?.id !== target?.id || selection !== data.selection || framedItem?.revision !== target?.revision) {
        draft = null; pointer = null;
      }
      framedItem = target;
      selection = data.selection;
      sample.dataset.frameId = target?.id || '';
      setText(active, target?.title || '纯色渐变');
      active.title = active.textContent;
      const frame = target && current?.ownerId === target.id && current.ownerRevision === target.revision ? current.node : null;
      const paused = frame?.tagName === 'VIDEO' && frame.paused ? frame.currentTime : -1;
      if (sourceNode !== frame || pausedAt !== paused) {
        stopCopy();
        sourceNode = frame; pausedAt = paused;
        canvas.hidden = !frame || !copyFrame(frame, canvas, 840);
      }
      if (frame?.tagName === 'VIDEO' && !frame.paused && !preview && !document.hidden && frame.requestVideoFrameCallback) {
        if (!callback) callback = frame.requestVideoFrameCallback(copyPlayingFrame);
      } else stopCopy();
      // The available local thumbnail covers network latency without requesting another original.
      const url = canvas.hidden && target?.previewUrl || '';
      if (previewUrl !== url) {
        previewUrl = url;
        thumb.hidden = true;
        if (url) thumb.src = url; else thumb.removeAttribute('src');
      }
      showEmpty();
      paint();
      guide.schedule();
    }
    function leave() { draft = null; pointer = null; paint(); }
    return {panel, draw, leave, schedule: guide.schedule, close() {
      stopCopy(); guide.close();
      draft = null; sourceNode = null;
      thumb.onload = thumb.onerror = null;
      canvas.width = canvas.height = 0;
    }};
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
    const framing = framingPanel();
    const mediaFeedback = el('p', 'background-media-note');
    mediaFeedback.id = 'background-media-status';
    mediaFeedback.setAttribute('role', 'status');
    const saved = el('p', 'background-saved');
    const automatic = makeRow('auto');
    const directory = el('div', 'background-directory');
    const path = el('small', 'background-path');
    const link = button('关联素材目录', 'folder', 'btn btn-outline', () => runCommand(link, 'backgrounds.folder'));
    const clear = button('取消关联', null, 'text-button', () => runCommand(clear, 'backgrounds.folder', {clear: true}));
    directory.append(link, path, clear);
    aside.append(framing.panel, saved, mediaFeedback, automatic.control, directory);

    const body = el('div', 'background-browser');
    const filters = el('div', 'background-filters');
    const search = el('input', 'background-search');
    search.type = 'search';
    search.placeholder = '搜索背景';
    search.setAttribute('aria-label', '搜索背景名称或来源');
    const source = el('select', 'background-source');
    source.setAttribute('aria-label', '背景来源');
    const refresh = button('刷新', 'refresh', 'btn btn-outline', () => runCommand(refresh, 'backgrounds.list', {refresh: true}));
    refresh.setAttribute('aria-label', '刷新背景库');
    filters.append(search, source, refresh);
    const types = el('div', 'background-types');
    types.setAttribute('role', 'toolbar');
    types.setAttribute('aria-label', '背景类型');
    const count = el('small', 'background-count');
    count.setAttribute('role', 'status');
    const list = el('div', 'background-list');
    list.id = 'background-candidates';
    list.setAttribute('role', 'toolbar');
    list.setAttribute('aria-label', '可选背景');
    list.setAttribute('aria-orientation', 'horizontal');
    const empty = el('p', 'background-no-results', '没有符合筛选条件的背景。');
    const cache = el('div', 'background-cache');
    const cacheButton = button('载入官网预览', null, 'text-button', loadPreviews);
    const cacheNote = el('p', 'background-cache-note');
    cacheNote.id = 'background-cache-status';
    cacheNote.setAttribute('role', 'status');
    cacheButton.setAttribute('aria-describedby', cacheNote.id);
    cache.append(cacheButton, cacheNote);
    const feedback = el('p', 'background-feedback');
    feedback.id = 'background-request-status';
    feedback.setAttribute('role', 'status');
    const more = button('显示更多', null, 'btn btn-outline background-more', () => focusAt(limit));
    const tabs = [];
    for (const [value, label] of [['', '全部'], ['image', '静态'], ['video', '动态']]) {
      const tab = button(label, null, 'background-type', () => { kind = value; filterChanged(); });
      tab.dataset.kind = value;
      tabs.push(tab);
    }
    types.append(...tabs, count);
    for (const control of [search, source, more, ...tabs]) control.setAttribute('aria-controls', list.id);
    body.append(filters, types, cache, feedback, list, empty, more);
    layout.append(aside, body);
    dialog.append(head, layout);

    const pageSize = 30;
    let kind = '', limit = pageSize, cursor = '';
    let catalogueItems = null, filtered = [], rows = new Map();
    let batch = null, cacheMessage = '', cacheError = false;
    const openingId = data.selection === 'auto' ? data.activeId : data.selection;
    const thumbnails = window.IntersectionObserver ? new IntersectionObserver(entries => {
      for (const {target, isIntersecting} of entries) {
        if (!isIntersecting) continue;
        thumbnails.unobserve(target);
        target.src = target.dataset.src;
      }
    }, {root: dialog, rootMargin: '120px 0px'}) : null;

    async function runCommand(control, action, payload) {
      if (operation) return;
      control.setAttribute('aria-busy', 'true');
      if (action === 'backgrounds.list') {
        for (const row of rows.values()) if (!row.img) row.previewUrl = '';
      }
      try { await update(action, payload); }
      finally { control.removeAttribute('aria-busy'); }
    }

    function makeRow(id) {
      const control = button(null, null, 'background-item', () => {
        if (operation || (id === data.selection && !failed.size && !requestError)) return;
        if (id !== data.selection) framing.leave();
        update('backgrounds.select', {id});
      });
      control.dataset.backgroundId = id;
      const thumb = el('span', 'background-thumb');
      thumb.setAttribute('aria-hidden', 'true');
      const glyph = el('span', 'background-glyph');
      thumb.append(glyph);
      const copy = el('span', 'background-item-copy');
      const name = el('strong');
      const detail = el('small', 'background-item-source');
      const facts = el('small', 'background-item-facts');
      const state = el('span', 'background-row-state');
      const mark = el('span', 'background-check');
      mark.title = '已保存';
      mark.append(icon('check', 16), el('span', 'sr-only', '已保存'));
      copy.append(name, detail, facts);
      control.append(thumb, copy, state, mark);
      return {control, thumb, glyph, name, detail, facts, state, mark, img: null, previewUrl: ''};
    }

    function updateThumbnail(row, url) {
      if (row.previewUrl === url) return;
      row.previewUrl = url;
      if (row.img) { thumbnails?.unobserve(row.img); row.img.remove(); row.img = null; }
      if (!url) return;
      const image = el('img');
      image.alt = '';
      image.decoding = 'async';
      image.loading = 'lazy';
      image.onerror = () => { image.remove(); if (row.img === image) row.img = null; };
      row.img = image;
      row.thumb.append(image);
      if (thumbnails) { image.dataset.src = url; thumbnails.observe(image); }
      else image.src = url;
    }

    function updateRow(row, item) {
      const {control, glyph, name, detail, facts, state, mark} = row;
      const type = item?.kind || 'auto';
      if (control.dataset.kind !== type) {
        control.dataset.kind = type;
        glyph.replaceChildren(icon(type === 'auto' ? 'compass' : type === 'video' ? 'play' : 'shots', 20));
      }
      setText(name, item?.title || '自动版本图');
      name.title = name.textContent;
      setText(detail, item ? item.source.replace(/^《蓝色星原：旅谣》(?=官网)/, '') : '跟随当前游戏版本');
      detail.title = item?.source || '';
      facts.hidden = !item;
      if (item) {
        const download = item.cached === false && isWebsiteArt(item) ? '按需下载' : '';
        setText(facts, [kinds[type], fileSize(item.bytes), download].filter(Boolean).join(' · '));
        updateThumbnail(row, item.previewUrl);
        positionFrame(row.thumb, item.focus);
      }
      const id = control.dataset.backgroundId;
      const picked = id === data.selection;
      const shown = id === current?.item.id;
      const loadError = id === data.activeId && failed.has(id);
      const saveError = id === requestError?.id;
      let status = shown ? '显示中' : '';
      if (saveError) status = '未保存';
      else if (loadError) status = '加载失败';
      else if (id === pending?.item.id) status = '载入中';
      showMessage(state, status, saveError || loadError);
      mark.hidden = !picked;
      control.dataset.active = String(shown);
      control.setAttribute('aria-pressed', String(picked));
      control.setAttribute('aria-busy', String(id === savingId));
      control.setAttribute('aria-disabled', String(Boolean(operation)));
      if (id === savingId || saveError) control.setAttribute('aria-describedby', feedback.id);
      else if (loadError || id === pending?.item.id) control.setAttribute('aria-describedby', mediaFeedback.id);
      else control.removeAttribute('aria-describedby');
    }

    function filterItems() {
      const terms = search.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
      filtered = Array.from(data.items.values()).filter(item => {
        if ((kind && kind !== item.kind) || (source.value && source.value !== item.source)) return false;
        const name = (item.title + ' ' + item.source).toLowerCase();
        return terms.every(term => name.includes(term));
      });
      // Reopening a large catalogue keeps the saved choice reachable in the first batch.
      const index = filtered.findIndex(item => item.id === openingId);
      if (index >= pageSize) filtered.unshift(...filtered.splice(index, 1));
    }

    function renderRows() {
      const focused = document.activeElement;
      const focusedId = list.contains(focused) && focused.dataset.backgroundId;
      const next = new Map();
      for (const item of filtered.slice(0, limit)) next.set(item.id, rows.get(item.id) || makeRow(item.id));
      const visible = Array.from(next.values(), row => row.control);
      list.dataset.count = String(visible.length);
      const old = Array.from(rows.values(), row => row.control);
      for (const [id, row] of rows) if (!next.has(id) && row.img) thumbnails?.unobserve(row.img);
      if (old.length !== visible.length || visible.some((node, index) => node !== old[index])) list.replaceChildren(...visible);
      rows = next;
      if (!rows.has(cursor)) cursor = [data.selection, current?.item.id, filtered[0]?.id].find(id => rows.has(id)) || '';
      for (const [id, row] of rows) row.control.tabIndex = id === cursor ? 0 : -1;
      more.hidden = filtered.length <= limit;
      if ((focusedId && document.activeElement !== focused) || (focused === more && more.hidden)) {
        (rows.get(focusedId)?.control || rows.get(cursor)?.control || search).focus({preventScroll: true});
      }
      empty.hidden = !data.items.size || Boolean(filtered.length);
      count.hidden = !hasCatalogue;
      setText(count, filtered.length + ' 项');
      for (const tab of tabs) {
        const selected = tab.dataset.kind === kind;
        tab.tabIndex = selected ? 0 : -1;
        tab.setAttribute('aria-pressed', String(selected));
      }
    }

    function cacheCandidates() {
      return filtered.filter(item => item.id.startsWith('web.') && item.kind === 'image' && item.cached === false);
    }

    function drawCache() {
      const candidates = cacheCandidates();
      cacheButton.hidden = !candidates.length;
      cacheButton.setAttribute('aria-disabled', String(Boolean(batch)));
      const bytes = candidates.reduce((sum, item) => sum + (item.bytes || 0), 0);
      const size = candidates.every(item => item.bytes !== null)
        ? '，共 ' + Number((bytes / 1000000).toFixed(2)) + ' MB' : '，部分容量未知';
      const scope = candidates.length ? '将下载当前筛选的 ' + candidates.length + ' 张官网静态原图' + size + '。关闭背景库可停止后续下载。' : '';
      const text = batch ? batch.progress : [cacheMessage, scope].filter(Boolean).join(' ');
      showMessage(cacheNote, text, !batch && cacheError);
      cache.hidden = cacheButton.hidden && !text;
      if (cacheButton.hidden && document.activeElement === cacheButton) search.focus({preventScroll: true});
    }

    async function loadPreviews() {
      if (batch || !dialog.hasAttribute('open')) return;
      const queue = cacheCandidates();
      if (!queue.length) return;
      batch = {progress: '', stopped: false};
      cacheMessage = '';
      const errors = [];
      let loaded = 0;
      for (const [index, item] of queue.entries()) {
        if (batch.stopped || !dialog.hasAttribute('open')) break;
        if (data.items.get(item.id)?.cached !== false) continue;
        batch.progress = '正在载入 ' + (index + 1) + '/' + queue.length + ' · ' + item.title;
        drawCache();
        try { await cachePreview(item.id); loaded++; }
        catch { errors.push(item.title); }
      }
      if (!batch.stopped) {
        cacheError = Boolean(errors.length);
        cacheMessage = '已载入 ' + loaded + ' 张预览。' + (cacheError ? '「' + errors.join('」「') + '」未能载入，可重试。' : '');
      }
      batch = null;
      if (dialog.hasAttribute('open')) drawCache();
    }

    function filterChanged() {
      if (batch) batch.stopped = true;
      cacheMessage = '';
      cacheError = false;
      limit = pageSize;
      filterItems();
      renderRows();
      draw();
    }

    function focusAt(index) {
      const item = filtered[Math.max(0, Math.min(index, filtered.length - 1))];
      if (!item) return;
      if (!rows.has(item.id)) {
        limit += pageSize;
        for (const next of filtered.slice(rows.size, limit)) {
          const row = makeRow(next.id);
          rows.set(next.id, row);
          row.control.tabIndex = -1;
          updateRow(row, next);
          list.append(row.control);
        }
        list.dataset.count = String(rows.size);
        more.hidden = filtered.length <= limit;
      }
      rows.get(item.id)?.control.focus();
    }

    function draw() {
      if (catalogueItems !== data.items) {
        catalogueItems = data.items;
        const names = Array.from(new Set(Array.from(data.items.values(), item => item.source)));
        const previous = source.value;
        if (source.options.length !== names.length + 1 || names.some((name, i) => source.options[i + 1].value !== name)) {
          source.replaceChildren(new Option('全部来源', ''));
          for (const name of names) source.add(new Option(name, name));
          source.value = names.includes(previous) ? previous : '';
        }
        filterItems();
        renderRows();
      }
      const selected = data.items.get(data.selection);
      const savedTitle = data.selection === 'auto' ? '自动版本图' : selected?.title || '上次选择的素材（暂缺）';
      setText(saved, hasCatalogue ? '已保存 · ' + savedTitle : '');
      framing.draw();
      showMessage(mediaFeedback, mediaStatus(), failed.has(data.activeId));
      if (!data.folder && document.activeElement === clear) link.focus({preventScroll: true});
      setText(path, data.folder);
      path.title = data.folder;
      path.hidden = clear.hidden = !data.folder;
      for (const control of [refresh, link, clear]) control.setAttribute('aria-disabled', String(Boolean(operation)));
      drawCache();
      updateRow(automatic, null);
      for (const [id, row] of rows) updateRow(row, data.items.get(id));
      const progress = {save: '正在保存选择…', frame: '正在保存取景…', folder: '正在更新素材目录…', refresh: '正在刷新背景库…', load: '正在读取背景库…'};
      showMessage(feedback, progress[operation] || requestError?.message || '', Boolean(requestError));
    }

    types.onkeydown = event => {
      const index = tabs.indexOf(event.target);
      if (index < 0 || event.altKey || event.ctrlKey || event.metaKey) return;
      const position = {ArrowLeft: (index + tabs.length - 1) % tabs.length, ArrowRight: (index + 1) % tabs.length, Home: 0, End: tabs.length - 1}[event.key];
      if (position === undefined) return;
      event.preventDefault();
      tabs[position].click();
      tabs[position].focus();
    };
    search.oninput = filterChanged;
    source.onchange = filterChanged;
    search.onkeydown = event => {
      if (event.isComposing || event.altKey || event.ctrlKey || event.metaKey) return;
      if (event.key === 'Escape' && search.value) {
        event.preventDefault();
        event.stopPropagation();
        search.value = '';
        filterChanged();
      } else if (event.key === 'ArrowDown' && rows.size) {
        event.preventDefault();
        rows.get(cursor).control.focus();
      }
    };
    list.addEventListener('focusin', event => {
      const id = event.target.dataset.backgroundId;
      if (!rows.has(id) || cursor === id) return;
      const old = rows.get(cursor);
      if (old) old.control.tabIndex = -1;
      cursor = id;
      rows.get(id).control.tabIndex = 0;
    });
    list.onkeydown = event => {
      const id = event.target.dataset.backgroundId;
      if (!rows.has(id) || event.altKey || event.ctrlKey || event.metaKey) return;
      const order = Array.from(rows.keys());
      const index = order.indexOf(id);
      const tracks = getComputedStyle(list).gridTemplateColumns.split(' ');
      const columns = tracks.filter(track => parseFloat(track) > 0).length || 1;
      const position = {ArrowLeft: index - 1, ArrowRight: index + 1, ArrowUp: index - columns, ArrowDown: index + columns,
        Home: 0, End: order.length - 1}[event.key];
      if (position === undefined) return;
      event.preventDefault();
      focusAt(position);
    };
    redraw = draw;
    dialog.addEventListener('click', event => {
      if (event.target !== dialog) return;
      const box = dialog.getBoundingClientRect();
      if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) dialog.close();
    });
    dialog.addEventListener('close', () => {
      if (batch) batch.stopped = true;
      redraw = library = null;
      thumbnails?.disconnect();
      framing.close();
      syncPlayback();
      if (requestError?.operation === 'frame') requestError = null;
      dialog.remove();
      restoreFocus(opener);
    }, {once: true});
    document.body.append(dialog);
    syncPlayback();
    sync();
    showDialog(dialog);
    framing.schedule();
    close.focus();
  }

  const motionChanged = () => { intent = 'auto'; reconcile(); };
  const playback = new MutationObserver(syncPlayback);
  playback.observe(document.body, {attributes: true, attributeFilter: ['data-page']});
  playback.observe(document.documentElement, {attributes: true, attributeFilter: ['data-effective-material']});
  if (motion.addEventListener) motion.addEventListener('change', motionChanged);
  else motion.addListener(motionChanged);
  if (window.ResizeObserver) new ResizeObserver(scheduleScenePalette).observe(stage);
  else window.addEventListener('hashchange', scheduleScenePalette);
  window.addEventListener('resize', scheduleScenePalette);
  document.addEventListener('visibilitychange', () => { refreshVideoScene(current?.node); reconcile(); scheduleScenePalette(); });
  window.addEventListener('online', () => {
    if ((requestError && requestError.operation !== 'frame') || failed.size) update('backgrounds.list', {refresh:true});
  });
  return {openLibrary, toolsBar, sync, load: () => update(), refresh: () => update('backgrounds.list', {refresh: true})};
}
