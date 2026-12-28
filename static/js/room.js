/**
 * Căn phòng nhỏ: chọn vật phẩm thì thấy ngay trong phòng, máy chủ lưu theo tài khoản.
 * Lưu lỗi thì trả vật phẩm cũ về chỗ cũ.
 */
(function () {
  const root = document.getElementById('room');
  if (!root) return;
  const tabs = [...root.querySelectorAll('[role="tab"]')];

  function openTab(tab, focus) {
    tabs.forEach(t => {
      const on = t === tab;
      t.setAttribute('aria-selected', String(on));
      t.tabIndex = on ? 0 : -1;
      document.getElementById(t.getAttribute('aria-controls')).hidden = !on;
    });
    if (focus) tab.focus();
  }

  function place(button) {
    const slot = button.dataset.slotTo;
    const el = root.querySelector(`[data-slot="${slot}"]`);
    const href = button.dataset.src || button.dataset.art;
    if (href) el.setAttribute('href', href); else el.removeAttribute('href');
    if (button.dataset.style) el.setAttribute('style', button.dataset.style);
    // Đồ vật nảy nhẹ khi đặt xuống; ảnh nhân vật thì đứng yên
    if (el.tagName === 'use') {
      el.classList.remove('is-placed');
      void el.getBoundingClientRect();
      el.classList.add('is-placed');
    }
    root.querySelectorAll(`[data-slot-to="${slot}"]`).forEach(b => b.setAttribute('aria-pressed', String(b === button)));
  }

  function equip(button) {
    const slot = button.dataset.slotTo;
    const before = root.querySelector(`[data-slot-to="${slot}"][aria-pressed="true"]`);
    if (button === before) return;
    place(button);
    fetch(root.dataset.url, {
      method: 'POST',
      body: new URLSearchParams({ slot, item: button.dataset.item }),
      headers: { 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]')?.content || '', Accept: 'application/json' },
    })
      .then(r => r.json().then(d => { if (!r.ok) throw new Error(d.error); }))
      .catch(e => {
        // Đã kịp chọn món khác trong lúc chờ thì không kéo về nữa
        if (before && button.getAttribute('aria-pressed') === 'true') place(before);
        showToast(e instanceof SyntaxError || e instanceof TypeError || !e.message ? 'Không lưu được, thử lại nhé.' : e.message, 'danger');
      });
  }

  root.addEventListener('click', e => {
    const tab = e.target.closest('[role="tab"]');
    if (tab) return openTab(tab);
    const item = e.target.closest('[data-item]');
    if (item) equip(item);
  });
  root.addEventListener('keydown', e => {
    const i = tabs.indexOf(e.target);
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (i < 0 || !step) return;
    e.preventDefault();
    openTab(tabs[(i + step + tabs.length) % tabs.length], true);
  });
})();
