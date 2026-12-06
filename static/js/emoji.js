/**
 * Life OS — bảng chọn emoji (và sticker trong trang chat).
 * Nút nào có thuộc tính data-emoji thì bấm vào sẽ mở bảng. Giá trị của data-emoji là selector của ô
 * nhập; để trống thì lấy ô nhập trong cùng form. Thêm data-emoji-stickers để có thêm các thẻ nhãn dán
 * (bộ nhãn dán hình trong LIFE_STICKER_PACKS, rồi sticker emoji trong LIFE_STICKERS): chọn một cái sẽ
 * phát sự kiện "life:sticker" (detail = mã nhãn dán hoặc emoji) từ chính nút đó.
 * Dữ liệu emoji nằm ở emoji-data.js. File này chỉ gắn sự kiện một lần dù nav.js chạy lại nhiều lần.
 */
(function () {
  if (window.__lifeEmoji) return;
  window.__lifeEmoji = true;

  const RECENT_KEY = 'lifeos.emoji.recent';
  const RECENT_MAX = 24;
  let panel = null, opener = null, target = null, tab = 0;

  const groups = () => window.LIFE_EMOJI || [];
  function recent() {
    try { return JSON.parse(localStorage.getItem(RECENT_KEY) || '[]').filter(x => typeof x === 'string').slice(0, RECENT_MAX); }
    catch (e) { return []; }
  }
  function remember(emoji) {
    try { localStorage.setItem(RECENT_KEY, JSON.stringify([emoji, ...recent().filter(x => x !== emoji)].slice(0, RECENT_MAX))); }
    catch (e) { /* chế độ riêng tư: bỏ qua */ }
  }

  function findTarget(button) {
    const selector = button.dataset.emoji;
    if (selector) return document.querySelector(selector);
    return button.closest('form')?.querySelector('input[type="text"], textarea') || null;
  }

  function insert(el, text) {
    const max = el.maxLength > 0 ? el.maxLength : Infinity;
    if (el.value.length + text.length > max) return;
    const start = el.selectionStart ?? el.value.length;
    const end = el.selectionEnd ?? start;
    el.value = el.value.slice(0, start) + text + el.value.slice(end);
    const caret = start + text.length;
    try { el.setSelectionRange(caret, caret); } catch (e) { /* ô không hỗ trợ chọn vùng */ }
    el.dispatchEvent(new Event('input', { bubbles: true }));
    // Màn hình cảm ứng: không focus lại để bàn phím ảo không bật lên che bảng emoji
    if (matchMedia('(hover: hover)').matches) el.focus({ preventScroll: true });
  }

  function picture(url) {
    const img = document.createElement('img');
    img.src = url; img.alt = ''; img.loading = 'lazy'; img.draggable = false;
    return img;
  }

  function tabs() {
    const list = [];
    if (opener?.hasAttribute('data-emoji-stickers')) {
      (window.LIFE_STICKER_PACKS || []).forEach(pack => {
        if (pack.items.length) list.push({ name: 'Nhãn dán ' + pack.name, image: pack.items[0].url, items: pack.items, sticker: true });
      });
      if ((window.LIFE_STICKERS || []).length) list.push({ name: 'Sticker', icon: '🎁', items: window.LIFE_STICKERS, sticker: true });
    }
    const used = recent();
    if (used.length) list.push({ name: 'Dùng gần đây', icon: '🕘', items: used });
    return list.concat(groups());
  }

  function render() {
    const all = tabs();
    tab = Math.min(tab, all.length - 1);
    const current = all[tab];
    const bar = document.createElement('div');
    bar.className = 'emoji-tabs';
    bar.setAttribute('role', 'tablist');
    all.forEach((group, index) => {
      const b = document.createElement('button');
      b.type = 'button';
      if (group.image) b.append(picture(group.image)); else b.textContent = group.icon;
      b.title = group.name;
      b.setAttribute('role', 'tab');
      b.setAttribute('aria-label', group.name);
      b.setAttribute('aria-selected', String(index === tab));
      if (index === tab) b.className = 'is-on';
      b.addEventListener('click', () => { tab = index; render(); });
      bar.append(b);
    });
    const title = document.createElement('div');
    title.className = 'emoji-title';
    title.textContent = current.sticker ? current.name + ': bấm để gửi ngay' : current.name;
    const grid = document.createElement('div');
    grid.className = 'emoji-grid' + (current.sticker ? ' is-stickers' : '') + (current.image ? ' is-images' : '');
    current.items.forEach((item, index) => {
      const b = document.createElement('button');
      b.type = 'button';
      // Nhãn dán hình là { id, url }; emoji và sticker emoji là một chuỗi
      if (item.url) { b.append(picture(item.url)); b.setAttribute('aria-label', `${current.name} ${index + 1}`); }
      else b.textContent = item;
      b.addEventListener('click', () => pick(item.id || item, !!current.sticker));
      grid.append(b);
    });
    panel.replaceChildren(bar, title, grid);
  }

  function pick(item, sticker) {
    if (!opener?.isConnected) { close(); return; }
    if (sticker) {
      const from = opener;
      close();
      from.dispatchEvent(new CustomEvent('life:sticker', { detail: item, bubbles: true }));
      return;
    }
    if (!target?.isConnected) { close(); return; }
    insert(target, item);
    remember(item);
  }

  function place() {
    const box = opener.getBoundingClientRect();
    const width = Math.min(340, window.innerWidth - 16);
    const height = Math.min(330, window.innerHeight - 16);
    panel.style.width = width + 'px';
    panel.style.height = height + 'px';
    panel.style.left = Math.max(8, Math.min(box.left, window.innerWidth - width - 8)) + 'px';
    const above = box.top - height - 8;
    panel.style.top = (above >= 8 ? above : Math.min(box.bottom + 8, window.innerHeight - height - 8)) + 'px';
  }

  function open(button) {
    close();
    opener = button;
    target = findTarget(button);
    if (!target && !button.hasAttribute('data-emoji-stickers')) { opener = null; return; }
    panel = document.createElement('div');
    panel.className = 'emoji-panel';
    panel.setAttribute('role', 'dialog');
    panel.setAttribute('aria-label', 'Chọn emoji');
    document.body.append(panel);
    tab = Math.max(0, tabs().findIndex(group => !group.sticker));
    render();
    place();
    button.setAttribute('aria-expanded', 'true');
  }

  function close() {
    opener?.setAttribute('aria-expanded', 'false');
    panel?.remove();
    panel = opener = target = null;
  }

  document.addEventListener('click', e => {
    const button = e.target.closest('[data-emoji]');
    if (button) {
      e.preventDefault();
      if (opener === button) close(); else open(button);
      return;
    }
    // composedPath: bấm một thẻ nhóm thì nút đó đã bị vẽ lại (rời khỏi DOM) trước khi sự kiện nổi tới đây
    if (panel && !e.composedPath().includes(panel)) close();
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && panel) { const from = opener; close(); from?.focus(); }
  });
  // Gửi form (đăng bình luận, gửi tin) hoặc đổi kích thước cửa sổ: đóng bảng
  document.addEventListener('submit', close, true);
  window.addEventListener('resize', close);
})();
