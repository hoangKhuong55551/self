/**
 * Life OS — bảng tin: cảm xúc, bình luận, trả lời, sửa bài, lưu bài, gửi bài qua tin nhắn chạy ngầm, không tải
 * lại trang; tải thêm bài cũ khi cuộn tới cuối; hộp thoại báo cáo vi phạm; xem trước ảnh ở ô soạn bài.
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

  // Hộp thoại báo cáo vi phạm dùng chung cho mọi nút [data-report] (bài viết, bình luận, người dùng, cộng đồng).
  // Gắn một lần cho cả phiên: nút có thể nằm ngoài danh sách bài (đầu trang cá nhân, đầu trang cộng đồng).
  if (!window.__lifeReport) {
    window.__lifeReport = true;
    document.addEventListener('click', e => {
      const button = e.target.closest('[data-report]');
      const modal = document.getElementById('reportModal');
      if (!button || !modal || !window.bootstrap) return;
      const form = modal.querySelector('form');
      form.reset();
      form.elements.kind.value = button.dataset.report;
      form.elements.target.value = button.dataset.reportId;
      modal.querySelector('#reportLabel').textContent = button.dataset.reportLabel || 'nội dung';
      window.bootstrap.Modal.getOrCreateInstance(modal).show();
    });
  }

  // ── Gợi ý nhắc tên: gõ "@" trong ô soạn bài, sửa bài, lời dẫn chia sẻ, bình luận thì hiện danh sách người ──
  // Gắn một lần cho cả phiên ở document nên dùng được cho cả thẻ bài vừa được máy chủ dựng lại.
  if (!window.__lifeMention) {
    window.__lifeMention = true;
    const FIELDS = '.composer textarea[name="body"], [data-post-list] form:not(.js-send-form) [name="body"]';
    // Phía trước @ không được là chữ, số, @ . / (giống MENTION trong social/text.py); sau @ là phần đang gõ
    const TOKEN = /(?:^|[^\p{L}\p{N}_@./])@([\p{L}\p{N}_.+-]{0,30})$/u;
    const cache = new Map();
    let panel = null, field = null, people = [], active = 0, start = 0, timer = 0, ticket = 0;

    const source = () => document.querySelector('script[data-mention-url]')?.dataset.mentionUrl;

    function close() {
      clearTimeout(timer);
      ticket++;
      if (panel) panel.hidden = true;
      field?.removeAttribute('aria-activedescendant');
      field = null;
      people = [];
    }

    function place() {
      if (!panel || panel.hidden || !field) return;
      const box = field.getBoundingClientRect();
      const view = window.visualViewport;   // trên điện thoại: phần màn hình còn lại phía trên bàn phím ảo
      const top = view ? view.offsetTop : 0;
      const height = view ? view.height : window.innerHeight;
      const width = Math.min(320, window.innerWidth - 16);
      panel.style.width = width + 'px';
      panel.style.left = Math.max(8, Math.min(box.left, window.innerWidth - width - 8)) + 'px';
      const below = top + height - box.bottom - 12;
      const above = box.top - top - 12;
      const wanted = Math.min(panel.scrollHeight, 288);
      if (below >= wanted || below >= above) {
        panel.style.top = box.bottom + 4 + 'px';
        panel.style.bottom = 'auto';
        panel.style.maxHeight = Math.max(96, Math.min(below, 288)) + 'px';
      } else {
        panel.style.top = 'auto';
        panel.style.bottom = window.innerHeight - box.top + 4 + 'px';
        panel.style.maxHeight = Math.max(96, Math.min(above, 288)) + 'px';
      }
    }

    function mark(index) {
      active = index;
      [...panel.children].forEach((row, i) => {
        row.classList.toggle('is-on', i === active);
        row.setAttribute('aria-selected', String(i === active));
      });
      const row = panel.children[active];
      if (row) { field.setAttribute('aria-activedescendant', row.id); row.scrollIntoView({ block: 'nearest' }); }
    }

    function pick(person) {
      const el = field;
      if (!el || !person) return;
      const caret = el.selectionStart ?? el.value.length;
      const after = el.value.slice(caret);
      const text = '@' + person.username + (after.startsWith(' ') ? '' : ' ');
      const max = el.maxLength > 0 ? el.maxLength : Infinity;
      close();
      if (el.value.length - (caret - start) + text.length > max) return;
      el.value = el.value.slice(0, start) + text + after;
      const at = start + text.length + (after.startsWith(' ') ? 1 : 0);
      el.focus({ preventScroll: true });
      try { el.setSelectionRange(at, at); } catch (e) { /* ô không hỗ trợ chọn vùng */ }
      el.dispatchEvent(new Event('input', { bubbles: true }));
    }

    function show(list) {
      people = list;
      if (!list.length) { if (panel) panel.hidden = true; return; }
      if (!panel) {
        panel = document.createElement('div');
        panel.className = 'mention-panel';
        panel.id = 'mentionPanel';
        panel.setAttribute('role', 'listbox');
        panel.setAttribute('aria-label', 'Gợi ý nhắc tên');
        // Không để ô nhập mất focus khi chạm / bấm vào một gợi ý (bàn phím ảo không bị thu lại)
        panel.addEventListener('pointerdown', e => e.preventDefault());
        panel.addEventListener('mousedown', e => e.preventDefault());
        panel.addEventListener('click', e => {
          const row = e.target.closest('[data-index]');
          if (row) pick(people[Number(row.dataset.index)]);
        });
        document.body.append(panel);
      }
      panel.replaceChildren(...list.map((person, index) => {
        const row = document.createElement('button');
        row.type = 'button';
        row.className = 'mention-item';
        row.id = 'mentionItem' + index;
        row.dataset.index = index;
        row.tabIndex = -1;
        row.setAttribute('role', 'option');
        const avatar = document.createElement('span');
        avatar.className = 'avatar-badge';
        avatar.setAttribute('aria-hidden', 'true');
        if (person.avatar) {
          const img = document.createElement('img');
          img.src = person.avatar; img.alt = '';
          avatar.append(img);
        } else {
          avatar.textContent = person.username.slice(0, 1).toUpperCase();
        }
        const label = document.createElement('span');
        label.className = 'mention-label';
        const name = document.createElement('span');
        name.className = 'mention-name';
        name.textContent = person.name;
        const user = document.createElement('span');
        user.className = 'mention-user';
        user.textContent = '@' + person.username;
        label.append(name, user);
        row.append(avatar, label);
        return row;
      }));
      panel.hidden = false;
      mark(0);
      place();
    }

    async function lookup(el, query) {
      const url = source();
      if (!url) return;
      const mine = ++ticket;
      try {
        if (!cache.has(query)) {
          const res = await fetch(url + '?q=' + encodeURIComponent(query), { credentials: 'same-origin', headers: { 'X-Requested-With': 'XMLHttpRequest' } });
          if (!res.ok || res.redirected) throw new Error('load');
          cache.set(query, (await res.json()).people || []);
          if (cache.size > 60) cache.delete(cache.keys().next().value);
        }
        if (mine !== ticket || document.activeElement !== el) return;   // đã gõ tiếp hoặc đã rời ô nhập
        field = el;
        show(cache.get(query));
      } catch (e) { /* mất mạng: không có gợi ý, vẫn gõ @tên bằng tay được */ }
    }

    function check(el) {
      const caret = el.selectionStart ?? el.value.length;
      const found = el.selectionEnd === caret ? TOKEN.exec(el.value.slice(0, caret)) : null;
      if (!found) { close(); return; }
      start = caret - found[1].length - 1;
      field = el;
      clearTimeout(timer);
      timer = setTimeout(() => lookup(el, found[1]), cache.has(found[1]) ? 0 : 140);
    }

    document.addEventListener('input', e => {
      if (e.target.matches?.(FIELDS)) check(e.target);
    });
    // Bấm / chạm để dời con trỏ vào giữa một "@tên" đang gõ dở thì gợi ý lại
    document.addEventListener('click', e => {
      if (e.target.closest?.('.mention-panel')) return;
      if (e.target.matches?.(FIELDS)) check(e.target); else close();
    });
    document.addEventListener('focusout', e => { if (e.target === field) close(); });
    document.addEventListener('keydown', e => {
      if (e.target !== field || !panel || panel.hidden || !people.length || e.isComposing) return;
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        mark((active + (e.key === 'ArrowDown' ? 1 : people.length - 1)) % people.length);
      } else if (e.key === 'Enter' || e.key === 'Tab') {
        e.preventDefault();   // Enter lúc này là chọn người, không phải gửi bình luận
        pick(people[active]);
      } else if (e.key === 'Escape') {
        e.preventDefault();
        close();
      }
    }, true);
    window.addEventListener('resize', place);
    window.addEventListener('scroll', place, { passive: true, capture: true });
    window.visualViewport?.addEventListener('resize', place);
    window.visualViewport?.addEventListener('scroll', place);
  }

  // Tải trang bài kế tiếp và nối vào danh sách (thay cho việc tải lại cả trang với ?before=)
  async function loadMore(link) {
    const list = link.closest('[data-post-list]');
    const wrap = link.closest('[data-more-wrap]');
    if (!list || !wrap || list.classList.contains('is-loading')) return;
    list.classList.add('is-loading');
    try {
      const res = await fetch(link.href, { credentials: 'same-origin', headers: { 'X-Requested-With': 'XMLHttpRequest' } });
      if (!res.ok || res.redirected) throw new Error('load');
      const holder = document.createElement('template');
      holder.innerHTML = (await res.text()).trim();
      // Bài vừa được đăng trong lúc đang đọc làm lệch trang: bỏ những bài đã có sẵn trên trang
      holder.content.querySelectorAll('[data-post]').forEach(card => {
        if (document.getElementById(card.id)) card.remove();
      });
      wrap.replaceWith(holder.content);
      watchMore(list);
    } catch (err) {
      link.dataset.failed = '1'; // không tự thử lại liên tục: người dùng bấm nút để thử lại
      window.showToast?.('Chưa tải được các bài cũ hơn, bấm để thử lại.', 'danger');
    } finally {
      list.classList.remove('is-loading');
    }
  }

  // Cuộn gần tới nút "Xem các bài cũ hơn" thì tự tải
  const scroller = 'IntersectionObserver' in window ? new IntersectionObserver(entries => {
    entries.forEach(entry => {
      if (entry.isIntersecting && entry.target.isConnected && !entry.target.dataset.failed) loadMore(entry.target);
    });
  }, { rootMargin: '600px 0px' }) : null;
  function watchMore(list) {
    const link = list.querySelector('[data-more]');
    if (link && scroller) scroller.observe(link);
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
      if (form.dataset.confirm && !window.confirm(form.dataset.confirm)) return;
      form.dataset.busy = '1';
      const body = new FormData(form);
      // Nút cảm xúc: cả cụm là một form, mỗi nút mang `kind` của mình
      if (e.submitter?.name) body.set(e.submitter.name, e.submitter.value);
      if (card.querySelector('.post-comments')) body.set('open', '1');
      // Giữ nguyên số bình luận đang hiện (đã bấm "Xem các bình luận cũ hơn") sau mỗi thao tác
      if (!body.has('shown') && card.dataset.shown) body.set('shown', card.dataset.shown);
      const keepScroll = !!e.submitter?.hasAttribute('data-keep-scroll');
      const heightBefore = card.offsetHeight;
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
        // Bình luận cũ được chèn phía trên: cuộn bù đúng phần cao thêm để chỗ đang đọc không bị đẩy xuống
        if (keepScroll) window.scrollBy(0, fresh.offsetHeight - heightBefore);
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
      const more = e.target.closest('[data-more]');
      if (more) {
        e.preventDefault();
        delete more.dataset.failed;
        loadMore(more);
        return;
      }
      const card = e.target.closest('[data-post]');
      if (!card) return;
      // Sửa bài: đổi phần nội dung thành ô soạn, Huỷ thì trả lại như cũ
      if (e.target.closest('[data-edit-toggle], [data-edit-cancel]')) {
        const editor = card.querySelector('.post-edit');
        const content = card.querySelector('.post-content');
        if (!editor) return;
        const opening = editor.hidden;
        if (!opening) editor.reset();
        editor.hidden = !opening;
        if (content) content.hidden = opening;
        if (opening) {
          const area = editor.querySelector('textarea');
          area.focus();
          area.setSelectionRange(area.value.length, area.value.length);
        }
        return;
      }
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
    watchMore(list);
    // Đè giữ trên Android hay bật menu ngữ cảnh: tắt riêng trên nút cảm xúc
    list.addEventListener('contextmenu', e => { if (e.target.closest('.react-main') && press) e.preventDefault(); });
  });

  // Ô soạn bài: xem trước các ảnh đã chọn; báo ngay khi chọn quá số ảnh hoặc ảnh quá lớn (đỡ một lượt tải lên)
  const image = document.getElementById('composerImage');
  const preview = document.getElementById('composerPreview');
  if (image && preview && !image.dataset.bound) {
    image.dataset.bound = '1';
    const thumbs = document.getElementById('composerThumbs');
    const note = document.getElementById('composerNote');
    const max = Number(image.dataset.max) || 1;
    const maxBytes = Number(image.dataset.maxBytes) || Infinity;
    let urls = [];
    const show = () => {
      urls.forEach(url => URL.revokeObjectURL(url));
      urls = [];
      thumbs.replaceChildren();
      let files = [...image.files];
      const problem = files.length > max ? `Mỗi bài viết tối đa ${max} ảnh.`
        : files.some(f => f.size > maxBytes) ? 'Có ảnh lớn hơn 8 MB.'
        : files.some(f => f.type && !f.type.startsWith('image/')) ? 'Bài viết chỉ đính kèm được ảnh.' : '';
      if (problem) {
        window.showToast?.(problem + ' Hãy chọn lại.', 'warning');
        image.value = '';
        files = [];
      }
      preview.hidden = !files.length;
      files.forEach(file => {
        const img = document.createElement('img');
        img.alt = file.name;
        img.src = URL.createObjectURL(file);
        urls.push(img.src);
        thumbs.append(img);
      });
      note.textContent = files.length > 1 ? `${files.length} ảnh` : files[0]?.name || '';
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
