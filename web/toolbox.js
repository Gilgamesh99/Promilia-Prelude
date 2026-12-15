const categories = {
  all: { label: '全部' },
  guide: { label: '攻略网站', glyph: 'news', action: '查看攻略' },
  tool: { label: '工具网站', glyph: 'compass', action: '打开工具' }
};

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
}

function button(className, action, text) {
  const node = el('button', className, text);
  node.type = 'button';
  node.addEventListener('click', action);
  return node;
}

function bookmark() {
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('aria-hidden', 'true');
  svg.setAttribute('focusable', 'false');
  svg.classList.add('toolbox-bookmark');
  const path = document.createElementNS(ns, 'path');
  path.setAttribute('d', 'M6 5.25A1.75 1.75 0 0 1 7.75 3.5h8.5A1.75 1.75 0 0 1 18 5.25V21l-6-4-6 4Z');
  svg.append(path);
  return svg;
}

function cover(item, category, icon) {
  const visual = el('div', 'toolbox-visual');
  visual.setAttribute('aria-hidden', 'true');
  const emblem = el('span', 'toolbox-emblem');
  let illustration = icon(category.glyph, 32);
  if (!item.custom) {
    const ns = 'http://www.w3.org/2000/svg';
    illustration = document.createElementNS(ns, 'svg');
    illustration.classList.add('tool-art');
    illustration.setAttribute('viewBox', '0 0 64 64');
    const use = document.createElementNS(ns, 'use');
    use.setAttribute('href', '/tool-art.svg#' + item.id);
    illustration.append(use);
  }
  emblem.append(illustration, icon('sparkle', 14), icon('sparkle', 9));
  visual.append(emblem);
  return visual;
}

function normalize(text) {
  return text.normalize('NFKC').trim().toLowerCase();
}

export function createToolbox({ open, notify, icon, setFavorite, edit }) {
  let query = '';
  let selected = 'all';
  let favoritesOnly = false;
  const canSave = typeof setFavorite === 'function';
  const pending = new Set();
  let syncFavorite;

  // A save can resolve after the host refreshes its items or replaces the view.
  async function save(id, value) {
    if (pending.has(id)) return;
    pending.add(id);
    syncFavorite(id);
    try {
      await setFavorite(id, value);
    } catch {
      value = !value;
      notify?.('收藏更新失败，请稍后重试。', 'error');
    } finally {
      pending.delete(id);
      syncFavorite(id, value);
    }
  }

  return function render(container, items, showAll = false) {
    if (showAll) { query = ''; selected = 'all'; favoritesOnly = false; }
    const root = el('div', 'toolbox');
    const bar = el('div', 'toolbox-bar');
    const search = el('div', 'toolbox-search');
    const input = el('input');
    input.type = 'search';
    input.placeholder = '搜索攻略和工具';
    input.setAttribute('aria-label', '搜索标题、主题、介绍或来源');
    input.value = query;
    input.addEventListener('input', () => {
      query = input.value;
      filter();
    });
    const clear = button('toolbox-clear', () => {
      query = input.value = '';
      filter();
      input.focus();
    });
    clear.setAttribute('aria-label', '清空搜索');
    clear.append(icon('close', 16));
    search.append(icon('search', 18), input, clear);

    const filters = el('div', 'toolbox-filters');
    filters.setAttribute('role', 'group');
    filters.setAttribute('aria-label', '内容分类');
    for (const [kind, category] of Object.entries(categories)) {
      const option = button('toolbox-filter', () => {
        selected = kind;
        filter();
      }, category.label);
      option.dataset.kind = kind;
      filters.append(option);
    }
    const only = button('toolbox-only', () => {
      favoritesOnly = !favoritesOnly;
      filter();
    });
    only.append(bookmark(), el('span', '', '只看收藏'));
    const count = el('span', 'toolbox-count');
    count.setAttribute('role', 'status');
    bar.append(search, filters);
    if (canSave) bar.append(only);
    bar.append(count);
    const add = button('btn btn-primary tool-add', () => edit(null, add));
    add.append(icon('plus', 16), el('span', '', '收录网站'));
    bar.append(add);

    const list = el('ul', 'toolbox-list');
    const cards = items.map((item, index) => {
      const category = categories[item.kind];
      const card = el('li', 'toolbox-card');
      card.dataset.kind = item.kind;
      card.dataset.id = item.id;
      const description = el('p', 'toolbox-description', item.description);
      description.id = 'toolbox-description-' + index;
      const heading = el('div', 'toolbox-heading');
      const meta = el('div', 'toolbox-meta');
      meta.append(icon(category.glyph, 15), el('span', 'toolbox-kind', category.label));
      if (item.topic) meta.append(el('span', 'toolbox-topic', item.topic));
      heading.append(meta, el('h2', '', item.title));
      const entry = {
        item, card, favorite: !!item.favorite,
        text: normalize([item.title, item.description, item.source, item.alternate && new URL(item.alternate).hostname, item.topic, category.label].join(' '))
      };
      if (canSave) {
        entry.toggle = button('toolbox-save', () => save(item.id, !entry.favorite));
        entry.toggle.append(bookmark());
        entry.toggle.setAttribute('aria-label', '收藏《' + item.title + '》');
        heading.append(entry.toggle);
      }
      const footer = el('div', 'toolbox-footer');
      const go = button('toolbox-open', () => open(item), category.action);
      go.setAttribute('aria-label', category.action + '《' + item.title + '》');
      go.setAttribute('aria-describedby', description.id);
      go.append(icon('external', 15));
      const source = el('span', 'toolbox-source', item.source);
      source.title = item.url;
      footer.append(source);
      if (item.alternate) {
        const backup = button('tool-edit tool-alternate', () => open(item, true), '备用站');
        const domain = new URL(item.alternate).hostname;
        backup.title = (item.id === 'growth' ? '按成长阶段查询奇波 · ' : '') + domain;
        backup.setAttribute('aria-label', '打开《' + item.title + '》备用站 ' + domain);
        footer.append(backup);
      }
      if (item.custom) {
        const modify = button('tool-edit', () => edit(item, modify), '编辑');
        modify.setAttribute('aria-label', '编辑《' + item.title + '》');
        footer.append(modify);
      }
      footer.append(go);
      card.addEventListener('click', event => {
        if (!event.target.closest('button') && !window.getSelection?.()?.toString()) go.click();
      });
      card.append(cover(item, category, icon), heading, description, footer);
      list.append(card);
      return entry;
    });

    const empty = el('div', 'empty-state toolbox-empty');
    const message = el('strong');
    const reset = button('btn btn-soft', () => {
      query = input.value = '';
      selected = 'all';
      favoritesOnly = false;
      filter();
      input.focus();
    }, '查看全部');
    reset.hidden = !cards.length;
    empty.append(icon('search', 27), message, reset);
    root.append(bar, list, empty);

    function filter() {
      clear.hidden = !query;
      const terms = normalize(query).split(/\s+/);
      for (const option of filters.children) {
        option.setAttribute('aria-pressed', String(option.dataset.kind === selected));
      }
      only.setAttribute('aria-pressed', String(favoritesOnly));
      let shown = 0;
      for (const { item, card, favorite, text } of cards) {
        card.hidden = (selected !== 'all' && item.kind !== selected) ||
          (favoritesOnly && !favorite) || !terms.every(term => text.includes(term));
        if (!card.hidden) shown++;
      }
      count.textContent = shown + ' 个网站';
      list.hidden = !shown;
      empty.hidden = !!shown;
      if (!shown) {
        if (!cards.length) message.textContent = '暂无工具或攻略';
        else if (favoritesOnly && !cards.some(card => card.favorite)) message.textContent = '还没有收藏';
        else message.textContent = '没有符合条件的内容';
      }
    }

    function updateToggle(entry) {
      const { item, toggle, favorite } = entry;
      toggle.title = favorite ? '取消收藏' : '收藏';
      toggle.setAttribute('aria-pressed', String(favorite));
      toggle.setAttribute('aria-busy', String(pending.has(item.id)));
      toggle.setAttribute('aria-disabled', String(pending.has(item.id)));
    }
    syncFavorite = (id, value) => {
      const entry = cards.find(card => card.item.id === id);
      if (!entry) return;
      const focused = document.activeElement === entry.toggle;
      if (value !== undefined) entry.favorite = value;
      updateToggle(entry);
      if (favoritesOnly && value !== undefined) {
        filter();
        if (focused && entry.card.hidden) {
          const index = cards.indexOf(entry);
          const visible = other => !other.card.hidden;
          const next = cards.slice(index + 1).find(visible) || cards.slice(0, index).reverse().find(visible);
          (next?.toggle || reset).focus();
        }
      }
    };
    if (canSave) cards.forEach(updateToggle);
    filter();
    container.replaceChildren(root);
    return add;
  };
}
