/**
 * Life OS — bảng tin: cảm xúc, bình luận, trả lời, lưu bài, gửi bài qua tin nhắn chạy ngầm, không tải lại trang.
 * Mỗi nút là một form POST thật (.js-post-form). Ở đây chỉ gửi form bằng fetch rồi thay cả thẻ
 * bài viết bằng bản mới do máy chủ dựng, nên không có HTML nào được ghép ở phía trình duyệt.
 * Sự kiện gắn vào từng danh sách bài (nằm trong <main>) vì nav.js chạy lại file này mỗi lần đổi trang.
 */
(function () {
  const csrf = () => document.querySelector('meta[name="csrf-token"]')?.content || '';
  const HOLD_MS = 380;      // đè giữ nút Thích bao lâu thì bảng cảm xúc hiện ra (màn hình cảm ứng)
  let shareTargets = null;  // bạn bè và nhóm để gửi bài qua tin nhắn: tải một lần cho cả trang

  function closePickers(except) {
    document.querySelectorAll('.react.is-open').forEach(box => { if (box !== except) box.classList.remove('is-open'); });
  }
  // Bấm ra ngoài thì đóng bảng cảm xúc đang mở. Gắn một lần cho cả phiên.
  if (!window.__lifeReactClose) {
    window.__lifeReactClose = true;
    document.addEventListener('click', e => closePickers(e.target.closest('.react.is-open')));
  }

  async function loadTargets(select) {
    if (select.dataset.loaded) return;
    select.dataset.loaded = '1';
    try {
      if (!shareTargets) {
        const res = await fetch(select.dataset.fwdTargets, { credentials: 'same-origin', headers: { 'X-Requested-With': 'XMLHttpRequest' } });
        if (!res.ok) throw new Error('load');
        shareTargets = await res.json();
      }
      [['Nhóm chat', shareTargets.groups], ['Bạn bè', shareTargets.friends]].forEach(([label, rows]) => {
        if (!rows.length) return;
        const group = document.createElement('optgroup');
        group.label = label;
        rows.forEach(row => group.append(new Option(row.label, row.value)));
        select.append(group);
      });
      if (!shareTargets.groups.length && !shareTargets.friends.length) select.options[0].textContent = 'Bạn chưa có bạn bè nào để gửi';
    } catch (e) {
      delete select.dataset.loaded;
      window.showToast?.('Chưa tải được danh sách bạn bè.', 'danger');
    }
  }

  document.querySelectorAll('[data-post-list]').forEach(list => {
    if (list.dataset.bound) return;
    list.dataset.bound = '1';

    list.addEventListener('submit', async e => {
      const form = e.target.closest('form.js-post-form, form.js-send-form');
      const card = form && form.closest('[data-post]');
      if (!card) return;
      e.preventDefault();
      if (form.dataset.busy) return;
      form.dataset.busy = '1';
      const body = new FormData(form);
      // Nút cảm xúc: cả cụm là một form, mỗi nút mang `kind` của mình
      if (e.submitter?.name) body.set(e.submitter.name, e.submitter.value);
      if (card.querySelector('.post-comments')) body.set('open', '1');
      const wasComment = form.classList.contains('comment-form') && !form.classList.contains('reply-form');
      const reactKey = form.classList.contains('react') ? form.dataset.react : null;
      try {
        const res = await fetch(form.action, {
          method: 'POST', credentials: 'same-origin', body,
          headers: { 'X-CSRFToken': csrf(), 'X-Requested-With': 'XMLHttpRequest' },
        });
        if (res.status === 400) {
          const out = await res.json().catch(() => ({}));
          window.showToast?.(out.error || 'Chưa làm được, thử lại nhé.', 'danger');
          return;
        }
        if (!res.ok || res.redirected) { location.reload(); return; } // bài đã bị xoá / hết phiên đăng nhập
        if (form.classList.contains('js-send-form')) {
          const out = await res.json().catch(() => ({}));
          window.showToast?.(out.message || 'Đã gửi.', 'success');
          form.reset();
          const panel = form.closest('.post-fwd');
          if (panel) panel.hidden = true;
          card.querySelector('[data-fwd-toggle]')?.setAttribute('aria-expanded', 'false');
          return;
        }
        const holder = document.createElement('template');
        holder.innerHTML = (await res.text()).trim();
        const fresh = holder.content.querySelector('[data-post]');
        if (!fresh) { location.reload(); return; }
        card.replaceWith(fresh);
        if (reactKey) {
          // Vừa chọn xong: giữ bảng cảm xúc đóng một lúc dù chuột vẫn đang nằm trên nút
          const box = [...fresh.querySelectorAll('.react')].find(el => el.dataset.react === reactKey);
          if (box) { box.classList.add('is-cooling'); setTimeout(() => box.classList.remove('is-cooling'), 1500); }
        }
        if (wasComment || form.action.endsWith('/comments/')) fresh.querySelector('.comment-form:not(.reply-form) input[name="body"]')?.focus();
      } catch (err) {
        window.showToast?.('Mất kết nối, thử lại nhé.', 'danger');
      } finally {
        delete form.dataset.busy;
      }
    });

    list.addEventListener('click', async e => {
      const card = e.target.closest('[data-post]');
      if (!card) return;
      const share = e.target.closest('[data-fwd-toggle]');
      if (share) {
        const panel = card.querySelector('.post-fwd');
        panel.hidden = !panel.hidden;
        share.setAttribute('aria-expanded', String(!panel.hidden));
        if (!panel.hidden) {
          const select = panel.querySelector('[data-fwd-targets]');
          if (select) loadTargets(select);
          panel.querySelector('textarea').focus();
        }
        return;
      }
      const copy = e.target.closest('[data-copy-link]');
      if (copy) {
        const link = new URL(copy.dataset.copyLink, location.origin).href;
        try {
          await navigator.clipboard.writeText(link);
          window.showToast?.('Đã sao chép liên kết bài viết.', 'success');
        } catch (err) {
          window.prompt?.('Sao chép liên kết:', link); // trình duyệt chặn clipboard: để người dùng tự chép
        }
        return;
      }
      const reply = e.target.closest('[data-reply-toggle]');
      if (reply) {
        const form = [...card.querySelectorAll('[data-reply-form]')].find(el => el.dataset.replyForm === reply.dataset.replyToggle);
        if (!form) return;
        card.querySelectorAll('[data-reply-form]').forEach(el => { if (el !== form) el.hidden = true; });
        form.hidden = false;
        const input = form.querySelector('input[name="body"]');
        input.placeholder = `Trả lời ${reply.dataset.replyName}...`;
        input.focus();
      }
    });

    // ── Đè giữ nút Thích để mở bảng cảm xúc; giữ nguyên ngón tay, kéo tới một cảm xúc rồi thả để chọn ──
    let press = null;
    const emojiAt = touch => document.elementFromPoint(touch.clientX, touch.clientY)?.closest('.react-picker button');
    const endPress = () => { if (press) { clearTimeout(press.timer); press.box.querySelectorAll('.is-aim').forEach(b => b.classList.remove('is-aim')); press = null; } };

    list.addEventListener('touchstart', e => {
      endPress();
      const main = e.target.closest('.react-main');
      if (!main || e.touches.length !== 1) return;
      const box = main.closest('.react');
      const { clientX: x, clientY: y } = e.touches[0];
      const state = { box, x, y, opened: false, timer: 0 };
      state.timer = setTimeout(() => {
        state.opened = true;
        closePickers(box);
        box.classList.add('is-open');
        navigator.vibrate?.(12);
      }, HOLD_MS);
      press = state;
    }, { passive: true });

    list.addEventListener('touchmove', e => {
      if (!press) return;
      const touch = e.touches[0];
      if (!press.opened) {
        if (Math.hypot(touch.clientX - press.x, touch.clientY - press.y) > 10) endPress(); // đang cuộn trang
        return;
      }
      e.preventDefault(); // bảng đã mở: kéo ngón tay là để chọn, không cuộn trang
      const aim = emojiAt(touch);
      press.box.querySelectorAll('.react-picker button').forEach(b => b.classList.toggle('is-aim', b === aim));
    }, { passive: false });

    list.addEventListener('touchend', e => {
      if (!press) return;
      const { box, opened } = press;
      const aim = opened ? emojiAt(e.changedTouches[0]) : null;
      endPress();
      if (!opened) return;        // chạm nhanh: để trình duyệt bấm nút như thường (Thích / bỏ)
      e.preventDefault();         // đè giữ: không tính là một lần bấm Thích
      if (aim && box.contains(aim)) box.requestSubmit(aim);
    });
    list.addEventListener('touchcancel', endPress);
    // Đè giữ trên Android hay bật menu ngữ cảnh: tắt riêng trên nút cảm xúc
    list.addEventListener('contextmenu', e => { if (e.target.closest('.react-main') && press) e.preventDefault(); });
  });

  // Ô soạn bài: hiện tên ảnh đã chọn
  const image = document.getElementById('composerImage');
  const preview = document.getElementById('composerPreview');
  if (image && preview && !image.dataset.bound) {
    image.dataset.bound = '1';
    const show = () => {
      const file = image.files[0];
      preview.hidden = !file;
      if (file) preview.querySelector('span').textContent = file.name;
    };
    image.addEventListener('change', show);
    preview.querySelector('button').addEventListener('click', () => { image.value = ''; show(); });
  }

  // Ô soạn bài ở bảng tin: đăng vào cộng đồng thì ai xem được do cộng đồng quyết định, nên ẩn ô chọn chế độ
  const target = document.getElementById('composerTarget');
  const visibility = document.getElementById('composerVisibility');
  if (target && visibility && !target.dataset.bound) {
    target.dataset.bound = '1';
    const sync = () => { visibility.hidden = visibility.disabled = !!target.value; };
    target.addEventListener('change', sync);
    sync();
  }
})();
