import { createToolbox } from './toolbox.js';

export function createToolPage({api, icon, el, button, iconButton, notify, note, busy, loading, showDialog, closeOnBackdrop}) {
  let page;
  const pending = new Set();
  const cards = createToolbox({
    icon, notify, edit,
    setFavorite: (id, favorite) => api('tools.favorite', {id, favorite}),
    async open({id}, alternate = false) {
      if (pending.has(id)) return;
      pending.add(id);
      try { await api(alternate ? 'tools.alternate' : 'tools.open', {id}); }
      catch (error) { notify(error.message || '无法打开网站，请检查默认浏览器。', 'error'); }
      finally { pending.delete(id); }
    }
  });

  function edit(item, origin) {
    const host = page;
    const dialog = el('dialog', 'site-dialog');
    dialog.setAttribute('aria-labelledby', 'site-title');
    const form = el('form');
    const heading = el('div', 'site-heading');
    const title = el('h2', '', item ? '编辑网站' : '收录网站');
    title.id = 'site-title';
    heading.append(title, iconButton('关闭', 'close', () => dialog.close()));
    const fields = el('div', 'site-fields');
    const addField = (name, label, node) => {
      const field = el('label', 'site-field');
      node.name = name;
      node.required = true;
      node.autocomplete = 'off';
      if (name !== 'kind') node.value = item?.[name] ?? '';
      field.append(el('span', '', label), node);
      fields.append(field);
      return node;
    };
    const url = addField('url', '网址', el('input'));
    url.type = 'url'; url.maxLength = 2048; url.placeholder = 'https://';
    const name = addField('title', '网站名称', el('input'));
    name.maxLength = 40; name.placeholder = '例如：奇波养成手册';
    const kind = el('select');
    for (const [value, label] of [['tool', '工具网站'], ['guide', '攻略网站']]) {
      const option = el('option', '', label);
      option.value = value;
      option.selected = value === (item?.kind || 'tool');
      kind.append(option);
    }
    addField('kind', '分类', kind);
    const description = addField('description', '功能说明', el('textarea'));
    description.rows = 3; description.maxLength = 100; description.placeholder = '这个网站可以帮你做什么？';
    const feedback = el('div', 'site-feedback');
    const actions = el('div', 'site-actions');
    const save = button(item ? '保存' : '收录', 'check', 'btn btn-primary');
    save.type = 'submit';
    const cancel = button('取消', null, 'btn btn-outline', () => dialog.close());
    let writing = false;
    let confirmRemoval = false;
    let returnTarget = origin;
    function resetRemoval() {
      confirmRemoval = false;
      if (item) remove.textContent = '删除';
      feedback.replaceChildren();
    }
    const remove = button('删除', null, 'btn site-remove', () => {
      if (confirmRemoval) return commit('tools.delete', {id: item.id}, '网站已删除。');
      confirmRemoval = true;
      remove.textContent = '确认删除';
      feedback.replaceChildren(note('删除后，网站和对应收藏将从本机移除。'));
    });
    form.addEventListener('input', resetRemoval);
    if (item) actions.append(remove);
    actions.append(cancel, save);
    form.append(heading, fields, el('p', 'site-hint', '请使用公开的 HTTPS 地址，避免保存含登录凭据或私人信息的链接。'), feedback, actions);
    dialog.append(form);
    async function commit(action, data, message) {
      if (writing) return;
      writing = true;
      feedback.replaceChildren();
      const controls = form.querySelectorAll('button, select, input, textarea');
      for (const field of controls) field.disabled = true;
      try {
        const result = await api(action, data);
        if (host.isConnected && page === host) {
          const add = cards(host, result.items, action === 'tools.save');
          const id = item?.id ?? result.items[0]?.id;
          const target = id && host.querySelector(`[data-id="${CSS.escape(id)}"] .toolbox-open`);
          returnTarget = target && !target.closest('li').hidden ? target : add;
        }
        notify(message);
        dialog.close();
      } catch (error) {
        feedback.replaceChildren(note(error.message, 'error'));
        for (const field of controls) field.disabled = false;
        writing = false;
        url.focus();
      }
    }
    form.addEventListener('submit', event => {
      event.preventDefault();
      const data = {url: url.value.trim(), title: name.value.trim(), kind: kind.value,
        description: description.value.trim().replace(/\s+/g, ' ')};
      if (item) data.id = item.id;
      commit('tools.save', data, item ? '网站已更新。' : '网站已收录。');
    });
    dialog.addEventListener('cancel', event => { if (writing) event.preventDefault(); });
    dialog.addEventListener('close', () => {
      dialog.remove();
      if (returnTarget.isConnected) returnTarget.focus();
    }, {once: true});
    closeOnBackdrop(dialog);
    document.body.append(dialog);
    showDialog(dialog);
    url.focus();
  }

  return async function renderTools(host) {
    page = host;
    host.replaceChildren(loading('正在读取网站…'));
    try {
      const result = await api('tools.list');
      if (host.isConnected && host === page) cards(host, result.items);
    } catch (error) {
      if (!host.isConnected) return;
      const retry = button('重试', 'refresh', 'btn btn-outline', () => busy(retry, () => renderTools(host)));
      host.replaceChildren(note(error.message, 'error'), retry);
    }
  };
}
