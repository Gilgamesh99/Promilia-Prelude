import { icon } from './icons.js';
import { showDialog } from './backgrounds.js';

function words(text) {
  return text.normalize('NFKD').toLowerCase().replace(/[\u0300-\u036f]/g, '').split(/[\s._'’:/-]+/u).filter(Boolean);
}

function indexEntry(entry, order) {
  const fields = [{ value: words(entry.label).join(''), weight: 0 }];
  for (const alias of [entry.id, ...(entry.keywords || [])]) {
    const parts = words(alias);
    fields.push({ value: parts.join(''), weight: 1 });
    // Spaced pinyin also supplies its initials, e.g. “zi yuan she zhi” → “zysz”.
    if (parts.length > 1 && parts.every(part => /^[a-z]+$/.test(part))) {
      fields.push({ value: parts.map(part => part[0]).join(''), weight: 1 });
    }
  }
  fields.push({ value: words(entry.group).join(''), weight: 6 });
  return { entry, order, fields };
}

function rank(fields, term) {
  let best = Infinity;
  for (const { value, weight } of fields) {
    const at = value.indexOf(term);
    if (at < 0) continue;
    const cost = value === term ? 0 : at === 0 ? 2 : 4;
    best = Math.min(best, weight + cost);
  }
  return best;
}

function search(records, terms) {
  const joined = terms.join('');
  return records.map(record => {
    let score = rank(record.fields, joined);
    if (terms.length > 1 && !Number.isFinite(score)) {
      score = 12 + terms.reduce((sum, term) => sum + rank(record.fields, term), 0);
    }
    return { record, score };
  }).filter(match => Number.isFinite(match.score))
    .sort((a, b) => a.score - b.score || a.record.order - b.record.order)
    .map(match => match.record);
}

function otherDialog(own) {
  if (document.body.classList.contains('drawer-open')) return true;
  const candidates = document.querySelectorAll('dialog[open], [aria-modal="true"], [role="dialog"], [role="alertdialog"]');
  return Array.from(candidates).some(node => node !== own && node.getClientRects().length > 0 && getComputedStyle(node).visibility === 'visible');
}

function element(tag, className, text) {
  const node = document.createElement(tag);
  node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function reportFailure(error) {
  const toast = element('div', 'toast toast-error');
  const message = element('span', '', error?.message || '暂时无法前往，请重试。');
  message.setAttribute('role', 'alert');
  const dismiss = element('button', 'icon-button toast-close');
  dismiss.type = 'button';
  dismiss.setAttribute('aria-label', '关闭提示');
  dismiss.append(icon('close', 15));
  dismiss.onclick = () => toast.remove();
  toast.append(icon('warning', 18), message, dismiss);
  (document.getElementById('toasts') || document.body).append(toast);
}

const composingKey = event => event.isComposing || event.keyCode === 229;

export function createCommands({ trigger, getEntries, prepare }) {
  let current = null;
  trigger.setAttribute('aria-haspopup', 'dialog');
  trigger.setAttribute('aria-keyshortcuts', 'Control+K Meta+K');
  if (!trigger.hasAttribute('aria-label')) trigger.setAttribute('aria-label', '快速前往');

  function open(invoker = trigger) {
    if (prepare) invoker = prepare(invoker);
    if (otherDialog(current?.dialog)) return false;
    if (current) {
      if (!current.composing) current.input.focus({ preventScroll: true });
      return true;
    }
    let records;
    try { records = getEntries().map(indexEntry); }
    catch (error) { reportFailure(error); return false; }
    const groups = new Map();
    for (const record of records) {
      const { group } = record.entry;
      if (!groups.has(group)) groups.set(group, []);
      groups.get(group).push(record);
    }
    const url = location.href;
    const selection = typeof invoker?.selectionStart === 'number'
      ? [invoker.selectionStart, invoker.selectionEnd, invoker.selectionDirection] : null;
    const dialog = element('dialog', 'commands-dialog');
    dialog.id = 'commands-dialog';
    dialog.setAttribute('aria-labelledby', 'commands-title');
    dialog.innerHTML = `
      <header class="commands-head">
        <h2 id="commands-title">快速前往</h2>
        <button type="button" class="icon-button commands-close" aria-label="关闭快速前往" title="关闭（Esc）"></button>
      </header>
      <label class="commands-search">
        <input id="commands-input" type="text" role="combobox" aria-label="搜索页面或功能" aria-autocomplete="list"
          aria-controls="commands-list" aria-expanded="true" aria-describedby="commands-help" placeholder="搜索名称、拼音或关键词"
          autocomplete="off" autocapitalize="off" spellcheck="false" enterkeyhint="go" autofocus>
      </label>
      <div class="commands-scroll">
        <div id="commands-list" role="listbox" aria-label="页面和功能"></div>
        <div class="commands-empty" hidden><strong></strong><p></p></div>
      </div>
      <footer class="commands-footer">
        <span class="commands-count" role="status" aria-atomic="true"></span>
        <span class="commands-keys" aria-hidden="true"><span><kbd>↑</kbd><kbd>↓</kbd> 选择</span>
          <span><kbd>Enter</kbd> 前往</span><span><kbd>Esc</kbd> 关闭</span></span>
      </footer>
      <span class="sr-only" id="commands-help">用上下方向键选择，按回车前往，按 Esc 关闭。</span>`;
    const closeButton = dialog.querySelector('.commands-close');
    closeButton.append(icon('close', 17));
    dialog.querySelector('.commands-search').prepend(icon('search', 20));
    const input = dialog.querySelector('input');
    const list = dialog.querySelector('[role="listbox"]');
    const scroll = dialog.querySelector('.commands-scroll');
    const empty = dialog.querySelector('.commands-empty');
    empty.prepend(icon('search', 24));
    const count = dialog.querySelector('.commands-count');
    const state = { dialog, input, composing: false, dismiss };
    let visible = [], options = [], active = -1, previousQuery;

    function activate(index, reveal = false) {
      const next = options[index];
      if (!next || index === active) return;
      options[active]?.setAttribute('aria-selected', 'false');
      active = index;
      next.setAttribute('aria-selected', 'true');
      input.setAttribute('aria-activedescendant', next.id);
      if (reveal) next.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    }

    function addOption(container, record, showGroup) {
      const { entry, order } = record;
      const option = element('div', 'commands-option');
      option.id = 'commands-option-' + order;
      option.dataset.index = String(visible.length);
      option.dataset.commandId = entry.id;
      option.setAttribute('role', 'option');
      option.setAttribute('aria-selected', 'false');
      const mark = element('span', 'commands-mark');
      mark.append(icon(entry.icon, 18));
      option.append(mark, element('span', 'commands-label', entry.label));
      if (showGroup) option.append(element('span', 'commands-context', entry.group));
      const arrow = icon('arrow', 16);
      arrow.classList.add('commands-arrow');
      option.append(arrow);
      container.append(option);
      visible.push(entry);
      options.push(option);
    }

    function render() {
      if (input.value === previousQuery) return;
      previousQuery = input.value;
      const terms = words(input.value);
      const fragment = document.createDocumentFragment();
      visible = []; options = []; active = -1;
      const searching = Boolean(input.value.trim());
      if (searching) {
        const matches = terms.length ? search(records, terms) : [];
        for (const record of matches) addOption(fragment, record, true);
      } else {
        for (const [name, items] of groups) {
          const group = element('div', 'commands-group');
          group.setAttribute('role', 'group');
          group.setAttribute('aria-label', name);
          const heading = element('div', 'commands-group-title', name);
          heading.setAttribute('aria-hidden', 'true');
          group.append(heading);
          for (const record of items) addOption(group, record, false);
          fragment.append(group);
        }
      }
      input.removeAttribute('aria-activedescendant');
      list.replaceChildren(fragment);
      scroll.scrollTop = 0;
      empty.hidden = visible.length > 0;
      if (!empty.hidden) {
        empty.querySelector('strong').textContent = searching ? '没有找到匹配项' : '暂无可前往的项目';
        empty.querySelector('p').textContent = searching ? '试试更短的名称、拼音或其他关键词。' : '';
      }
      count.textContent = searching ? visible.length + ' 项结果' : '共 ' + visible.length + ' 项';
      activate(0);
    }

    function focusPageIfIdle(previous = trigger) {
      const focused = document.activeElement;
      if ((focused === document.body || focused === trigger || focused === previous) && !otherDialog()) {
        (document.getElementById('page-title') || document.querySelector('main[tabindex]') || trigger).focus({ preventScroll: true });
      }
    }

    function leave() {
      if (location.href === url) return;
      const hadFocus = dialog.contains(document.activeElement);
      dismiss(false);
      // A router may already have tried to focus the new heading while the modal made it inert.
      if (hadFocus) focusPageIfIdle(invoker);
    }
    function dismiss(restore = true) {
      if (current !== state) return;
      current = null;
      window.removeEventListener('hashchange', leave, true);
      const focused = document.activeElement;
      if (dialog.hasAttribute('open')) dialog.close();
      dialog.remove();
      trigger.removeAttribute('aria-controls');
      if (restore && location.href === url && !otherDialog() &&
          (dialog.contains(focused) || focused === document.body || focused === invoker)) {
        const target = invoker?.isConnected && invoker !== document.body && invoker.getClientRects().length ? invoker : trigger;
        target.focus({ preventScroll: true });
        if (selection && target === invoker && typeof target.selectionStart === 'number') target.setSelectionRange(...selection);
      }
    }

    function run(index) {
      const entry = visible[index];
      if (!entry || current !== state) return;
      dismiss(false);
      // Invoke synchronously so a command can focus a field or open its own modal in the user gesture.
      try { Promise.resolve(entry.run()).catch(reportFailure); }
      catch (error) { reportFailure(error); }
      if (location.href === url) focusPageIfIdle();
    }

    closeButton.onclick = () => dismiss();
    dialog.addEventListener('close', () => dismiss(), { once: true });
    dialog.addEventListener('cancel', event => {
      event.preventDefault();
      if (!state.composing) dismiss();
    });
    dialog.addEventListener('click', event => {
      if (event.target !== dialog) return;
      const box = dialog.getBoundingClientRect();
      if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) dismiss();
    });
    input.addEventListener('compositionstart', () => { state.composing = true; });
    input.addEventListener('compositionend', () => { state.composing = false; render(); });
    input.addEventListener('input', event => { if (!state.composing && !event.isComposing) render(); });
    dialog.addEventListener('keydown', event => {
      if (event.defaultPrevented || state.composing || composingKey(event) || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) {
        // The legacy dialog helper otherwise handles modified or composing Escape a second time.
        if (event.key === 'Escape' && !dialog.showModal) event.stopImmediatePropagation();
        return;
      }
      if (event.key === 'Escape') { event.preventDefault(); dismiss(); return; }
      if (event.target !== input || !visible.length) return;
      if (event.key === 'Enter') { event.preventDefault(); if (!event.repeat) run(active); return; }
      if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
      event.preventDefault();
      const step = event.key === 'ArrowDown' ? 1 : -1;
      activate((active + step + visible.length) % visible.length, true);
    });
    const optionAt = event => event.target.closest('[role="option"]');
    list.addEventListener('mousedown', event => { if (event.button === 0 && optionAt(event)) event.preventDefault(); });
    list.addEventListener('pointermove', event => {
      const option = optionAt(event);
      if (option && event.pointerType !== 'touch' && !event.buttons) activate(Number(option.dataset.index));
    });
    list.addEventListener('click', event => {
      const option = optionAt(event);
      if (option && !state.composing) run(Number(option.dataset.index));
    });
    current = state;
    render();
    document.body.append(dialog);
    trigger.setAttribute('aria-controls', dialog.id);
    showDialog(dialog);
    input.focus({ preventScroll: true });
    window.addEventListener('hashchange', leave, true);
    return true;
  }

  function shortcut(event) {
    if (event.defaultPrevented || composingKey(event) || current?.composing || event.altKey || event.shiftKey ||
        event.ctrlKey === event.metaKey || event.key.toLowerCase() !== 'k' || (event.repeat && !current)) return;
    if (open(document.activeElement)) event.preventDefault();
  }
  const click = () => open(trigger);
  trigger.addEventListener('click', click);
  window.addEventListener('keydown', shortcut);
  return { open, destroy() {
    window.removeEventListener('keydown', shortcut);
    trigger.removeEventListener('click', click);
    current?.dismiss();
  } };
}
