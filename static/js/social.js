/**
 * Life OS — bảng tin: cảm xúc, bình luận, lưu bài chạy ngầm, không tải lại trang.
 * Mỗi nút là một form POST thật (.js-post-form). Ở đây chỉ gửi form bằng fetch rồi thay cả thẻ
 * bài viết bằng bản mới do máy chủ dựng, nên không có HTML nào được ghép ở phía trình duyệt.
 * Sự kiện gắn vào từng danh sách bài (nằm trong <main>) vì nav.js chạy lại file này mỗi lần đổi trang.
 */
(function () {
  const csrf = () => document.querySelector('meta[name="csrf-token"]')?.content || '';

  document.querySelectorAll('[data-post-list]').forEach(list => {
    if (list.dataset.bound) return;
    list.dataset.bound = '1';

    list.addEventListener('submit', async e => {
      const form = e.target.closest('form.js-post-form');
      const card = form && form.closest('[data-post]');
      if (!card) return;
      e.preventDefault();
      if (form.dataset.busy) return;
      form.dataset.busy = '1';
      const body = new FormData(form);
      if (card.querySelector('.post-comments')) body.set('open', '1');
      const wasComment = form.classList.contains('comment-form');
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
        const holder = document.createElement('template');
        holder.innerHTML = (await res.text()).trim();
        const fresh = holder.content.querySelector('[data-post]');
        if (!fresh) { location.reload(); return; }
        card.replaceWith(fresh);
        if (wasComment || form.action.endsWith('/comments/')) fresh.querySelector('.comment-form input[name="body"]')?.focus();
      } catch (err) {
        window.showToast?.('Mất kết nối, thử lại nhé.', 'danger');
      } finally {
        delete form.dataset.busy;
      }
    });

    list.addEventListener('click', e => {
      const card = e.target.closest('[data-post]');
      if (!card) return;
      const share = e.target.closest('[data-share-toggle]');
      if (share) {
        const form = card.querySelector('.post-share-form');
        form.hidden = !form.hidden;
        share.setAttribute('aria-expanded', String(!form.hidden));
        if (!form.hidden) form.querySelector('textarea').focus();
        return;
      }
      const more = e.target.closest('[data-react-toggle]');
      if (more) {
        const box = more.closest('.react');
        const open = box.classList.toggle('is-open');
        more.setAttribute('aria-expanded', String(open));
      }
    });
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
})();
