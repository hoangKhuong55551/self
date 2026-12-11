/**
 * Life OS — trang trò chuyện.
 * Máy chủ chạy WSGI (không có WebSocket) nên trang hỏi tin mới định kỳ: 3 giây một lần khi đang
 * trò chuyện, thưa dần khi không ai nhắn, và dừng hẳn khi tab bị ẩn.
 * Dùng chung cho chat hai người và nhóm. Tin nhắn có thể là chữ, ảnh, file, tin nhắn thoại, sticker,
 * một bài viết được chia sẻ, hoặc dòng thông báo của nhóm. Gọi thoại / video chỉ có ở chat hai người.
 * Mỗi tin có thanh công cụ: bày tỏ cảm xúc, trả lời (trích tin đó), thu hồi (tin của mình). Tin bị thu hồi
 * hoặc đổi cảm xúc ở máy khác được máy chủ trả về trong `changed` của lần hỏi kế tiếp và vẽ lại tại chỗ.
 */
(function () {
  const dataEl = document.getElementById('chatData');
  const log = document.getElementById('chatLog');
  if (!dataEl || !log) return;

  const data = JSON.parse(dataEl.textContent);
  window.LIFE_STICKERS = data.stickers || [];
  window.LIFE_STICKER_PACKS = data.sticker_packs || [];
  const form = document.getElementById('chatForm');
  const input = document.getElementById('chatInput');
  const sendBtn = document.getElementById('chatSend');
  const olderBtn = document.getElementById('chatOlder');
  const csrf = () => document.querySelector('meta[name="csrf-token"]')?.content || '';

  const FAST = 3000, SLOW = 10000, QUIET_AFTER = 60000;
  let seen = data.seen || 0;
  // Mốc hỏi tin mới: chỉ tăng theo những gì máy chủ trả về, không tính tin mình vừa gửi,
  // để tin của người kia gửi cùng lúc (id nhỏ hơn) không bị bỏ sót.
  let cursor = 0;
  let stamp = data.stamp || '';   // mốc thời gian của máy chủ: hỏi các tin đã đổi kể từ mốc này
  let replyTo = null;             // tin đang được trả lời: {id, sender, text}
  let timer = null;
  let polling = false;
  let lastActivity = Date.now();
  let lastTyped = 0;              // lần gõ gần nhất: lần hỏi kế tiếp báo cho máy chủ "đang nhập"
  const TYPING_FOR = 4000;
  const typingEl = document.getElementById('chatTyping');
  const presenceEl = document.getElementById('chatPresence');

  // "An đang nhập..." phía trên ô soạn tin (tên do máy chủ gửi, chỉ đặt bằng textContent)
  function showTyping(names) {
    if (!typingEl) return;
    names = names || [];
    typingEl.hidden = !names.length;
    if (!names.length) return;
    const who = names.length > 2 ? `${names[0]}, ${names[1]} và ${names.length - 2} người khác`
      : names.join(' và ');
    typingEl.textContent = `${who} đang nhập...`;
  }

  // Dòng dưới tên người kia: "Đang hoạt động" / "Hoạt động 5 phút trước", hoặc tên đăng nhập khi họ ẩn trạng thái
  function showPresence(state) {
    if (!presenceEl) return;
    presenceEl.textContent = '';
    if (!state) { presenceEl.textContent = presenceEl.dataset.base || ''; return; }
    const line = document.createElement('span');
    if (state.online) {
      line.className = 'text-success';
      const dot = document.createElement('i');
      dot.className = 'bi bi-circle-fill';
      dot.style.fontSize = '0.5rem';
      line.append(dot, ' ');
    }
    line.append(state.label);
    presenceEl.append(line);
  }

  const ids = () => [...log.querySelectorAll('.chat-msg[data-id]')].map(el => Number(el.dataset.id));
  const lastId = () => Math.max(0, ...ids());
  const firstId = () => Math.min(...ids());
  const nearBottom = (slack = 120) => log.scrollHeight - log.scrollTop - log.clientHeight < slack;
  const toBottom = () => { log.scrollTop = log.scrollHeight; };

  const clock = seconds => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, '0')}`;
  let playing = null; // tin nhắn thoại đang phát: mỗi lúc chỉ phát một cái

  // Trình phát tin nhắn thoại. File thu từ trình duyệt thường không ghi sẵn độ dài nên dùng số giây máy chủ lưu.
  function voice(att) {
    const box = document.createElement('div');
    box.className = 'chat-voice';
    const play = document.createElement('button');
    play.type = 'button';
    play.className = 'chat-voice-play';
    play.setAttribute('aria-label', 'Phát tin nhắn thoại');
    const icon = document.createElement('i');
    icon.className = 'bi bi-play-fill';
    play.append(icon);
    const bar = document.createElement('span');
    bar.className = 'chat-voice-bar';
    const fill = document.createElement('span');
    bar.append(fill);
    const time = document.createElement('span');
    time.className = 'chat-voice-time';
    time.textContent = clock(att.duration || 0);
    box.append(play, bar, time);

    let audio = null;
    const total = () => (audio && Number.isFinite(audio.duration) && audio.duration) || att.duration || 1;
    const reset = () => {
      icon.className = 'bi bi-play-fill';
      play.setAttribute('aria-label', 'Phát tin nhắn thoại');
    };
    play.addEventListener('click', () => {
      if (!audio) {
        audio = new Audio(att.url);
        audio.addEventListener('timeupdate', () => {
          fill.style.width = Math.min(100, audio.currentTime / total() * 100) + '%';
          time.textContent = clock(audio.currentTime);
        });
        audio.addEventListener('pause', reset);
        audio.addEventListener('ended', () => { fill.style.width = '0'; time.textContent = clock(att.duration || 0); });
        audio.addEventListener('error', () => { reset(); window.showToast?.('Không phát được tin nhắn thoại này.', 'danger'); });
      }
      if (!audio.paused) { audio.pause(); return; }
      if (playing && playing !== audio) playing.pause();
      playing = audio;
      audio.play().then(() => {
        icon.className = 'bi bi-pause-fill';
        play.setAttribute('aria-label', 'Tạm dừng');
      }).catch(() => {});
    });
    return box;
  }

  function postCard(post) {
    if (post.gone) {
      const gone = document.createElement('div');
      gone.className = 'chat-post is-gone';
      gone.textContent = 'Bài viết đã bị xoá hoặc bạn không có quyền xem.';
      return gone;
    }
    const link = document.createElement('a');
    link.className = 'chat-post';
    link.href = post.url;
    if (post.image) {
      const img = document.createElement('img');
      img.src = post.image; img.alt = ''; img.loading = 'lazy';
      link.append(img);
    }
    const meta = document.createElement('span');
    meta.className = 'chat-post-meta';
    const author = document.createElement('strong');
    author.textContent = 'Bài viết của ' + post.author;
    const text = document.createElement('span');
    text.textContent = post.text || (post.image ? 'Ảnh' : '');
    meta.append(author, text);
    link.append(meta);
    return link;
  }

  // Một dòng tóm tắt tin nhắn, cho thanh "Đang trả lời"
  function summary(m) {
    if (m.body) return m.body;
    if (m.sticker) return 'Nhãn dán';
    const att = m.attachment;
    if (att) return att.image ? '📷 Ảnh' : att.audio ? '🎤 Tin nhắn thoại' : '📎 ' + att.name;
    return m.post ? '🔗 Bài viết được chia sẻ' : '';
  }

  function toolButton(icon, label) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'chat-tool';
    button.title = label;
    button.setAttribute('aria-label', label);
    const i = document.createElement('i');
    i.className = 'bi ' + icon;
    button.append(i);
    return button;
  }

  function closePickers() {
    log.querySelectorAll('.chat-picker').forEach(el => el.remove());
  }

  // Bảng chọn cảm xúc của một tin: bấm lại cảm xúc đang chọn là gỡ
  function togglePicker(m, tools) {
    const open = tools.querySelector('.chat-picker');
    closePickers();
    if (open) return;
    const picker = document.createElement('div');
    picker.className = 'chat-picker';
    picker.setAttribute('role', 'group');
    picker.setAttribute('aria-label', 'Chọn cảm xúc');
    (data.reactions || []).forEach(r => {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = r.emoji;
      button.title = r.label;
      button.setAttribute('aria-label', r.label);
      if (m.my_reaction === r.kind) button.classList.add('is-on');
      button.addEventListener('click', () => { closePickers(); act(m.id, 'react', { kind: r.kind }); });
      picker.append(button);
    });
    tools.append(picker);
    picker.querySelector('button')?.focus();
  }

  // Thu hồi / bày tỏ cảm xúc: máy chủ trả về tin đã cập nhật, vẽ lại đúng tin đó
  async function act(id, action, fields) {
    const payload = new FormData();
    Object.entries(fields || {}).forEach(([key, value]) => payload.append(key, value));
    try {
      const res = await fetch(data.message_url.replace('__id__', id).replace('__action__', action), {
        method: 'POST', credentials: 'same-origin',
        headers: { 'X-CSRFToken': csrf(), 'X-Requested-With': 'XMLHttpRequest' },
        body: payload,
      });
      const out = await res.json().catch(() => ({}));
      if (!res.ok || !out.ok) {
        window.showToast?.(out.error || 'Chưa làm được, thử lại nhé.', 'danger');
        return;
      }
      update(out.message);
    } catch (e) {
      window.showToast?.('Mất kết nối, thử lại nhé.', 'danger');
    }
  }

  function setReply(m) {
    const bar = document.getElementById('chatReply');
    replyTo = m ? { id: m.id, sender: m.mine ? 'chính bạn' : (m.sender || data.partner_name || 'tin nhắn này'), text: summary(m) } : null;
    if (!bar) return;
    bar.hidden = !replyTo;
    if (replyTo) {
      document.getElementById('chatReplyName').textContent = replyTo.sender;
      document.getElementById('chatReplyText').textContent = replyTo.text;
      input?.focus();
    }
  }

  function jumpTo(id) {
    const row = log.querySelector(`.chat-msg[data-id="${Number(id)}"]`);
    if (!row) { window.showToast?.('Tin được trả lời nằm ở phần cũ hơn. Bấm "Xem tin cũ hơn" để tải.', 'info'); return; }
    row.scrollIntoView({ block: 'center', behavior: 'smooth' });
    row.classList.add('is-flash');
    setTimeout(() => row.classList.remove('is-flash'), 1600);
  }

  // Mở hộp thoại báo cáo (social/partials/report_modal.html) cho một tin nhắn của người khác
  function reportMessage(m) {
    const modal = document.getElementById('reportModal');
    if (!modal || !window.bootstrap) return;
    const form = modal.querySelector('form');
    form.reset();
    form.elements.kind.value = 'message';
    form.elements.target.value = m.id;
    modal.querySelector('#reportLabel').textContent = 'tin nhắn' + (m.sender ? ' của ' + m.sender : '');
    window.bootstrap.Modal.getOrCreateInstance(modal).show();
  }

  function bubble(m) {
    const row = document.createElement('div');
    row.dataset.id = m.id;
    // Chỉ dùng textContent / thuộc tính: nội dung và tên file của người khác không bao giờ thành HTML
    if (m.system) {
      row.className = 'chat-msg chat-system';
      row.textContent = m.body;
      return row;
    }
    row.className = 'chat-msg' + (m.mine ? ' is-mine' : '');
    const stack = document.createElement('div');
    stack.className = 'chat-stack';
    if (m.sender) {
      const who = document.createElement('span');
      who.className = 'chat-sender';
      who.textContent = m.sender;
      stack.append(who);
    }
    const time = document.createElement('span');
    time.className = 'chat-time';
    time.textContent = m.time;
    if (m.deleted) {
      const gone = document.createElement('div');
      gone.className = 'chat-bubble is-deleted';
      gone.textContent = 'Tin nhắn đã thu hồi';
      stack.append(gone);
      row.append(stack, time);
      return row;
    }
    if (m.reply) {
      const quote = document.createElement('button');
      quote.type = 'button';
      quote.className = 'chat-reply';
      quote.title = 'Tới tin được trả lời';
      const who = document.createElement('strong');
      who.textContent = 'Trả lời ' + m.reply.sender;
      const text = document.createElement('span');
      text.textContent = m.reply.text;
      quote.append(who, text);
      quote.addEventListener('click', () => jumpTo(m.reply.id));
      stack.append(quote);
    }
    if (m.sticker) {
      const sticker = document.createElement('div');
      sticker.className = 'chat-sticker';
      if (m.sticker_url) {
        // Nhãn dán hình: ảnh tĩnh của máy chủ (URL do máy chủ dựng từ mã nhãn dán)
        sticker.classList.add('is-image');
        const img = document.createElement('img');
        img.src = m.sticker_url; img.alt = 'Nhãn dán'; img.draggable = false;
        img.addEventListener('load', () => { if (nearBottom(img.height + 160)) toBottom(); });
        sticker.append(img);
      } else {
        sticker.textContent = m.sticker;
        sticker.setAttribute('role', 'img');
        sticker.setAttribute('aria-label', 'Sticker ' + m.sticker);
      }
      stack.append(sticker);
    } else {
      stack.append(content(m));
    }

    const tools = document.createElement('div');
    tools.className = 'chat-tools';
    const react = toolButton('bi-emoji-smile', 'Bày tỏ cảm xúc');
    react.addEventListener('click', () => togglePicker(m, tools));
    tools.append(react);
    if (data.can_send) {
      const reply = toolButton('bi-reply-fill', 'Trả lời tin này');
      reply.addEventListener('click', () => setReply(m));
      tools.append(reply);
    }
    if (m.mine) {
      const unsend = toolButton('bi-trash3', 'Thu hồi tin nhắn');
      unsend.addEventListener('click', () => {
        if (window.confirm('Thu hồi tin nhắn này? Nội dung sẽ bị xoá với cả hai bên và không khôi phục được.')) act(m.id, 'unsend');
      });
      tools.append(unsend);
    } else {
      const flag = toolButton('bi-flag', 'Báo cáo tin nhắn');
      flag.addEventListener('click', () => reportMessage(m));
      tools.append(flag);
    }
    if (m.reactions && m.reactions.length) {
      const chip = document.createElement('button');
      chip.type = 'button';
      chip.className = 'chat-reacts' + (m.my_reaction ? ' is-mine-reaction' : '');
      const total = m.reactions.reduce((sum, r) => sum + r.n, 0);
      chip.textContent = m.reactions.slice(0, 3).map(r => r.emoji).join('') + (total > 1 ? ' ' + total : '');
      chip.title = m.reactions.map(r => `${r.emoji} ${r.n}`).join('  ');
      chip.setAttribute('aria-label', `${total} lượt bày tỏ cảm xúc. Bấm để chọn cảm xúc của bạn`);
      chip.addEventListener('click', () => togglePicker(m, tools));
      stack.append(chip);
    }
    row.append(stack, time, tools);
    return row;
  }

  // Bong bóng của một tin không phải sticker: ảnh / tin nhắn thoại / file, bài viết được chia sẻ, chữ
  function content(m) {
    const body = document.createElement('div');
    body.className = 'chat-bubble';
    const att = m.attachment;
    if (att && att.image) {
      body.classList.add('has-image');
      const link = document.createElement('a');
      link.className = 'chat-image';
      link.href = att.url; link.target = '_blank'; link.rel = 'noopener';
      const img = document.createElement('img');
      img.src = att.url; img.alt = 'Ảnh: ' + att.name;
      img.addEventListener('load', () => { if (nearBottom(img.height + 160)) toBottom(); });
      link.append(img);
      body.append(link);
    } else if (att && att.audio) {
      body.append(voice(att));
    } else if (att) {
      const link = document.createElement('a');
      link.className = 'chat-file';
      link.href = att.url; link.setAttribute('download', '');
      const icon = document.createElement('i');
      icon.className = 'bi bi-file-earmark-arrow-down';
      const meta = document.createElement('span');
      meta.className = 'min-w-0';
      const name = document.createElement('span');
      name.className = 'chat-file-name'; name.textContent = att.name;
      const size = document.createElement('span');
      size.className = 'chat-file-size'; size.textContent = att.size;
      meta.append(name, size);
      link.append(icon, meta);
      body.append(link);
    }
    if (m.post) body.append(postCard(m.post));
    if (m.body) {
      const text = document.createElement('div');
      text.className = 'chat-text';
      text.textContent = m.body;
      body.append(text);
    }
    return body;
  }

  // Vẽ lại một tin đang hiện (vừa bị thu hồi hoặc đổi cảm xúc); tin chưa tải về thì bỏ qua
  function update(m) {
    const old = log.querySelector(`.chat-msg[data-id="${Number(m.id)}"]`);
    if (!old) return;
    // Tin nhắn thoại của dòng này có thể đang phát: dừng lại, vì trình phát cũ sắp bị thay
    if (playing && old.querySelector('.chat-voice')) { playing.pause(); playing = null; }
    old.replaceWith(bubble(m));
    if (m.deleted && replyTo && replyTo.id === m.id) setReply(null);
  }

  function dayLabel(day) {
    const el = document.createElement('div');
    el.className = 'chat-day';
    el.dataset.day = day;
    el.textContent = day;
    return el;
  }

  function append(messages) {
    const known = new Set(ids());
    let added = 0;
    messages.forEach(m => {
      if (known.has(m.id)) return;
      document.getElementById('chatEmpty')?.remove();
      const days = log.querySelectorAll('.chat-day');
      // Tin đến trễ (id nhỏ hơn tin đang hiện) được chèn vào đúng chỗ theo thứ tự gửi
      const later = [...log.querySelectorAll('.chat-msg[data-id]')].find(el => Number(el.dataset.id) > m.id);
      if (later) {
        later.before(bubble(m));
      } else {
        if (!days.length || days[days.length - 1].dataset.day !== m.day) log.append(dayLabel(m.day));
        log.append(bubble(m));
      }
      known.add(m.id);
      added++;
    });
    return added;
  }

  function prepend(messages) {
    const anchor = log.querySelector('.chat-day, .chat-msg');
    const before = log.scrollHeight;
    const frag = document.createDocumentFragment();
    let day = null;
    messages.forEach(m => {
      if (m.day !== day) { frag.append(dayLabel(m.day)); day = m.day; }
      frag.append(bubble(m));
    });
    // Ngày đầu của phần đang hiện trùng ngày cuối của phần vừa tải: bỏ nhãn bị lặp
    if (anchor && anchor.classList.contains('chat-day') && anchor.dataset.day === day) anchor.remove();
    log.insertBefore(frag, log.querySelector('.chat-day, .chat-msg'));
    log.scrollTop += log.scrollHeight - before; // giữ nguyên chỗ đang đọc
  }

  // "Đã xem" nằm dưới tin mới nhất của mình mà người kia đã đọc
  function showSeen() {
    log.querySelector('.chat-seen')?.remove();
    if (!seen) return;
    const mine = [...log.querySelectorAll('.chat-msg.is-mine')].filter(el => Number(el.dataset.id) <= seen).pop();
    if (!mine) return;
    const mark = document.createElement('div');
    mark.className = 'chat-seen';
    mark.textContent = 'Đã xem';
    mine.after(mark);
  }

  function closeChat() {
    if (!form) return;
    form.hidden = true;
    recorder.cancel();
    document.querySelector('.chat-hint')?.remove();
    const note = document.createElement('div');
    note.className = 'chat-closed';
    note.textContent = 'Hai bạn không còn là bạn bè nên không nhắn tiếp được.';
    form.after(note);
  }

  async function poll() {
    if (!log.isConnected) { stop(); return; } // nav.js đã chuyển sang trang khác
    if (polling || document.hidden) return;
    polling = true;
    try {
      const typing = input && input.value.trim() && Date.now() - lastTyped < TYPING_FOR ? '&typing=1' : '';
      const res = await fetch(`${data.messages_url}?after=${cursor}&since=${encodeURIComponent(stamp)}${typing}`, {
        credentials: 'same-origin', headers: { 'X-Requested-With': 'XMLHttpRequest' },
      });
      if (res.status === 404 || res.redirected) { stop(); return; } // mất quyền xem hoặc hết phiên đăng nhập
      if (!res.ok) return;
      const out = await res.json();
      const stick = nearBottom();
      out.messages.forEach(m => { cursor = Math.max(cursor, m.id); });
      if (append(out.messages)) {
        lastActivity = Date.now();
        if (stick) toBottom();
      }
      (out.changed || []).forEach(update);
      if (out.stamp) stamp = out.stamp;
      showTyping(out.typing);
      if ('presence' in out) showPresence(out.presence);
      if (out.seen !== seen) { seen = out.seen; showSeen(); if (stick) toBottom(); }
      if (!out.can_send && data.can_send) { data.can_send = false; closeChat(); }
      if (out.call) window.LifeCall?.ring(out.call);
    } catch (e) {
      /* mất mạng tạm thời: lần hỏi sau thử lại */
    } finally {
      polling = false;
    }
  }

  function schedule() {
    clearTimeout(timer);
    if (document.hidden) return;
    const delay = Date.now() - lastActivity > QUIET_AFTER ? SLOW : FAST;
    timer = setTimeout(async () => { await poll(); if (timer !== null) schedule(); }, delay);
  }
  function stop() { clearTimeout(timer); timer = null; }

  document.addEventListener('visibilitychange', () => {
    if (document.hidden) { clearTimeout(timer); return; }
    if (timer !== null) { lastActivity = Date.now(); poll().then(schedule); }
  });

  // ── Gửi tin ──
  function grow() {
    input.style.height = 'auto';
    input.style.height = Math.min(input.scrollHeight, 140) + 'px';
  }

  // ── Ảnh / file đính kèm: chọn bằng nút kẹp giấy, dán từ clipboard hoặc kéo thả vào khung chat ──
  const fileInput = document.getElementById('chatFile');
  const attachBar = document.getElementById('chatAttach');
  let pending = null;

  const sizeLabel = n => n < 1024 ? n + ' B' : n < 1048576 ? Math.round(n / 1024) + ' KB' : (n / 1048576).toFixed(1).replace('.', ',') + ' MB';

  function attach(file) {
    if (file) {
      const isImage = /^image\/(jpeg|png|webp|gif|bmp)$/.test(file.type);
      const limit = isImage ? data.max_image_bytes : data.max_file_bytes;
      if (file.size > limit) {
        window.showToast?.(isImage ? 'Ảnh tối đa 8 MB.' : 'File tối đa 5 MB.', 'warning');
        file = null;
      } else if (!file.size) {
        window.showToast?.('File đang trống.', 'warning');
        file = null;
      }
    }
    pending = file || null;
    if (fileInput) fileInput.value = ''; // file đi theo biến pending, không theo ô chọn file
    updateButtons();
    if (!attachBar) return;
    attachBar.hidden = !pending;
    if (pending) {
      document.getElementById('chatAttachName').textContent = pending.name;
      document.getElementById('chatAttachSize').textContent = sizeLabel(pending.size);
      input?.focus();
    }
  }

  if (form && fileInput) {
    fileInput.addEventListener('change', () => attach(fileInput.files[0]));
    document.getElementById('chatAttachClear')?.addEventListener('click', () => attach(null));
    input.addEventListener('paste', e => {
      const file = [...(e.clipboardData?.files || [])][0];
      if (file) { e.preventDefault(); attach(file); }
    });
    const chat = document.getElementById('chat');
    const hasFiles = e => [...(e.dataTransfer?.types || [])].includes('Files');
    chat.addEventListener('dragover', e => { if (hasFiles(e)) { e.preventDefault(); chat.classList.add('is-dropping'); } });
    chat.addEventListener('dragleave', e => { if (!chat.contains(e.relatedTarget)) chat.classList.remove('is-dropping'); });
    chat.addEventListener('drop', e => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      chat.classList.remove('is-dropping');
      attach(e.dataTransfer.files[0]);
    });
  }

  // Gửi một tin bất kỳ (chữ, file, sticker, tin nhắn thoại). Trả về true nếu máy chủ nhận.
  async function deliver(payload) {
    if (replyTo) payload.append('reply_to', replyTo.id);
    try {
      const res = await fetch(data.send_url, {
        method: 'POST', credentials: 'same-origin',
        headers: { 'X-CSRFToken': csrf(), 'X-Requested-With': 'XMLHttpRequest' },
        body: payload,
      });
      const out = await res.json().catch(() => ({}));
      if (!res.ok || !out.ok) {
        window.showToast?.(out.error || 'Chưa gửi được tin nhắn, thử lại nhé.', 'danger');
        return false;
      }
      append([out.message]);
      setReply(null);
      showSeen();
      toBottom();
      lastActivity = Date.now();
      lastTyped = 0;   // đã gửi: không còn "đang nhập"
      schedule();
      return true;
    } catch (e) {
      window.showToast?.('Mất kết nối, tin nhắn chưa được gửi.', 'danger');
      return false;
    }
  }

  async function send() {
    const body = input.value.trim();
    if (!body && !pending || sendBtn.disabled) return;
    sendBtn.disabled = true;
    const payload = new FormData();
    payload.append('body', body);
    if (pending) payload.append('file', pending, pending.name);
    if (await deliver(payload)) {
      input.value = '';
      attach(null);
      grow();
    }
    sendBtn.disabled = false;
    updateButtons();
    input.focus();
  }

  // ── Tin nhắn thoại: thu bằng MediaRecorder rồi gửi như một file ──
  const micBtn = document.getElementById('chatMic');
  const recorder = (function () {
    const bar = document.getElementById('chatRecord');
    const timeEl = document.getElementById('chatRecordTime');
    const supported = !!(bar && micBtn && window.MediaRecorder && navigator.mediaDevices?.getUserMedia);
    let rec = null, stream = null, chunks = [], startedAt = 0, ticker = null, keep = false, opening = false;

    function finish() {
      clearInterval(ticker);
      stream?.getTracks().forEach(t => t.stop());
      bar.hidden = true;
      if (data.can_send) form.hidden = false;
      rec = stream = null;
    }

    async function start() {
      if (!supported || rec || opening) return;
      opening = true;
      try {
        stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      } catch (e) {
        window.showToast?.(e && e.name === 'NotAllowedError' ? 'Bạn cần cho phép dùng micro để thu âm.' : 'Không mở được micro.', 'danger');
        return;
      } finally {
        opening = false;
      }
      const type = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus'].find(t => MediaRecorder.isTypeSupported(t));
      const current = rec = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
      chunks = [];
      keep = false;
      current.addEventListener('dataavailable', e => { if (e.data.size) chunks.push(e.data); });
      current.addEventListener('stop', async () => {
        const seconds = (Date.now() - startedAt) / 1000;
        const mime = current.mimeType || type || 'audio/webm';
        const blob = new Blob(chunks, { type: mime });
        finish();
        if (!keep) return;
        if (seconds < 1 || !blob.size) { window.showToast?.('Tin nhắn thoại ngắn quá.', 'warning'); return; }
        const payload = new FormData();
        payload.append('voice', '1');
        payload.append('duration', String(Math.round(seconds)));
        payload.append('file', blob, mime.includes('mp4') ? 'voice.m4a' : mime.includes('ogg') ? 'voice.ogg' : 'voice.webm');
        await deliver(payload);
      });
      current.start();
      startedAt = Date.now();
      bar.hidden = false;
      form.hidden = true;
      timeEl.textContent = '0:00';
      ticker = setInterval(() => {
        const seconds = (Date.now() - startedAt) / 1000;
        timeEl.textContent = clock(seconds);
        // Hết thời lượng cho phép thì tự gửi; đã rời trang chat thì bỏ
        if (seconds >= data.max_voice_seconds || !log.isConnected) stop(log.isConnected);
      }, 250);
    }

    function stop(send) {
      if (!rec) return;
      keep = send;
      if (rec.state !== 'inactive') rec.stop(); else finish();
    }

    if (supported) {
      micBtn.addEventListener('click', start);
      document.getElementById('chatRecordCancel').addEventListener('click', () => stop(false));
      document.getElementById('chatRecordSend').addEventListener('click', () => stop(true));
    }
    return { supported, cancel: () => stop(false) };
  })();

  // Đang gõ chữ hoặc có file chờ gửi thì hiện nút gửi, còn không thì hiện nút micro (như Messenger)
  function updateButtons() {
    if (!micBtn || !sendBtn || !input) return;
    const typing = !!(input.value.trim() || pending);
    micBtn.hidden = typing || !recorder.supported;
    sendBtn.hidden = !typing && recorder.supported;
  }

  if (form && input) {
    form.addEventListener('submit', e => { e.preventDefault(); send(); });
    // Đang gõ: giữ nhịp hỏi nhanh để người kia thấy "đang nhập" kịp lúc
    input.addEventListener('input', () => { grow(); updateButtons(); lastTyped = lastActivity = Date.now(); });
    input.addEventListener('keydown', e => {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
    });
    // Bảng emoji (emoji.js) báo sticker vừa chọn: gửi ngay thành một tin riêng
    form.addEventListener('life:sticker', e => {
      const payload = new FormData();
      payload.append('sticker', e.detail);
      deliver(payload);
    });
    updateButtons();
  }

  document.getElementById('chatReplyClear')?.addEventListener('click', () => setReply(null));
  // Chạm vào một tin (màn hình cảm ứng) để hiện thanh công cụ của nó; chạm ra ngoài thì ẩn và đóng bảng cảm xúc
  document.addEventListener('click', e => {
    if (!log.isConnected) return;
    if (!e.target.closest('.chat-tools, .chat-reacts')) closePickers();
    const row = e.target.closest('.chat-msg');
    log.querySelectorAll('.chat-msg.is-active').forEach(el => { if (el !== row) el.classList.remove('is-active'); });
    if (row && log.contains(row) && !row.classList.contains('chat-system') && !e.target.closest('a, button, audio')) {
      row.classList.toggle('is-active');
    }
  });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') { closePickers(); if (replyTo) setReply(null); } });

  // Nhóm chat: mở / đóng bảng thành viên
  const groupToggle = document.getElementById('groupToggle');
  const groupPanel = document.getElementById('groupPanel');
  groupToggle?.addEventListener('click', () => {
    groupPanel.hidden = !groupPanel.hidden;
    groupToggle.setAttribute('aria-expanded', String(!groupPanel.hidden));
  });

  olderBtn?.addEventListener('click', async () => {
    olderBtn.disabled = true;
    try {
      const res = await fetch(`${data.messages_url}?before=${firstId()}`, {
        credentials: 'same-origin', headers: { 'X-Requested-With': 'XMLHttpRequest' },
      });
      if (!res.ok) throw new Error('load');
      const out = await res.json();
      prepend(out.messages);
      if (!out.has_older) olderBtn.remove();
    } catch (e) {
      window.showToast?.('Chưa tải được tin cũ hơn.', 'danger');
    } finally {
      olderBtn.disabled = false;
    }
  });

  // ── Gọi thoại / video và chia sẻ màn hình (WebRTC, chỉ ở chat hai người) ──
  // Tiếng và hình đi thẳng giữa hai trình duyệt. Máy chủ chỉ chuyển offer / answer; mỗi bên đợi gom xong
  // địa chỉ mạng (ICE) rồi mới gửi nên không cần kênh riêng cho từng candidate.
  // Lời mời nào cũng có sẵn một đường hình (chưa phát gì) và một kênh dữ liệu. Nhờ vậy bật camera hay
  // chia sẻ màn hình giữa cuộc gọi chỉ là đổi nguồn phát (replaceTrack), không phải thương lượng lại;
  // kênh dữ liệu báo cho bên kia biết mình đang phát camera, màn hình hay không phát hình.
  window.LifeCall = (function () {
    const panel = document.getElementById('callPanel');
    const callBtn = document.getElementById('callBtn');
    const videoBtn = document.getElementById('videoBtn');
    if (!panel || !window.RTCPeerConnection || !navigator.mediaDevices?.getUserMedia) {
      // trình duyệt không hỗ trợ, hoặc trang không chạy trên https
      if (callBtn) callBtn.hidden = true;
      if (videoBtn) videoBtn.hidden = true;
      return { ring() {} };
    }
    const title = document.getElementById('callTitle');
    const status = document.getElementById('callStatus');
    const acceptBtn = document.getElementById('callAccept');
    const muteBtn = document.getElementById('callMute');
    const cameraBtn = document.getElementById('callCamera');
    const screenBtn = document.getElementById('callScreen');
    const endBtn = document.getElementById('callEnd');
    const endLabel = document.getElementById('callEndLabel');
    const audio = document.getElementById('callAudio');
    const stage = document.getElementById('callStage');
    const stageNote = document.getElementById('callStageNote');
    const remoteVideo = document.getElementById('callRemote');
    const localVideo = document.getElementById('callLocal');
    const canShareScreen = !!navigator.mediaDevices.getDisplayMedia;
    // Máy chủ STUN / TURN do máy chủ cấu hình (DJANGO_TURN_URLS). Không có TURN thì hai máy ở sau NAT chặt
    // (4G, wifi công ty) có thể không nối được với nhau.
    const ICE = { iceServers: data.ice_servers && data.ice_servers.length ? data.ice_servers
      : [{ urls: ['stun:stun.l.google.com:19302', 'stun:stun1.l.google.com:19302'] }] };
    const CAMERA = { width: { ideal: 1280 }, height: { ideal: 720 }, facingMode: 'user' };

    let call = null;      // {id, status, outgoing, kind, offer, answer}
    let pc = null, mic = null, cam = null, screen = null, videoTx = null, channel = null;
    let remoteVideoMode = '';   // bên kia đang phát: '' | 'camera' | 'screen'
    let shownLocal = null, watch = null, ticker = null, startedAt = 0, busy = false;
    const url = (id, action = '') => data.call_url.replace('__id__', id) + action;

    function show(heading, text, { accept = false, controls = false, end = 'Kết thúc' } = {}) {
      panel.hidden = false;
      title.textContent = heading;
      status.textContent = text;
      acceptBtn.hidden = !accept;
      muteBtn.hidden = !controls;
      cameraBtn.hidden = !controls || !videoTx;
      screenBtn.hidden = !controls || !videoTx || !canShareScreen;
      endLabel.textContent = end;
      if (callBtn) callBtn.disabled = true;
      if (videoBtn) videoBtn.disabled = true;
    }

    // Khung hình: hình bên kia ở giữa, hình của mình (camera hoặc màn hình đang chia sẻ) ở góc
    function renderStage() {
      const local = screen || cam;
      stage.hidden = !pc || !(local || remoteVideoMode);
      remoteVideo.hidden = !remoteVideoMode;
      stage.classList.toggle('is-screen', remoteVideoMode === 'screen');
      stageNote.textContent = remoteVideoMode === 'screen' ? `${data.partner_name} đang chia sẻ màn hình`
        : remoteVideoMode ? '' : `${data.partner_name} chưa bật camera`;
      stageNote.classList.toggle('is-caption', !!remoteVideoMode);
      if (local !== shownLocal) {
        shownLocal = local;
        localVideo.srcObject = local ? new MediaStream([local]) : null;
      }
      localVideo.hidden = !local;
      localVideo.classList.toggle('is-screen', !!screen);
      cameraBtn.setAttribute('aria-pressed', String(!!cam));
      cameraBtn.querySelector('i').className = cam ? 'bi bi-camera-video-fill' : 'bi bi-camera-video-off-fill';
      screenBtn.setAttribute('aria-pressed', String(!!screen));
      screenBtn.classList.toggle('btn-primary', !!screen);
      screenBtn.classList.toggle('btn-outline-secondary', !screen);
    }

    function tellPeer() {
      if (channel?.readyState === 'open') channel.send(JSON.stringify({ video: screen ? 'screen' : cam ? 'camera' : '' }));
    }

    function bindChannel(ch) {
      channel = ch;
      ch.addEventListener('open', tellPeer);
      ch.addEventListener('message', e => {
        try {
          const mode = JSON.parse(e.data).video;
          remoteVideoMode = mode === 'screen' || mode === 'camera' ? mode : '';
          renderStage();
          if (remoteVideoMode) remoteVideo.play?.().catch(() => {});
        } catch (err) { /* gói tin lạ: bỏ qua */ }
      });
    }

    function cleanup(message) {
      clearInterval(watch); clearInterval(ticker);
      watch = ticker = null;
      [mic, cam, screen].forEach(track => { if (track) { track.onended = null; track.stop(); } });
      try { channel?.close(); } catch (e) { /* đã đóng */ }
      pc?.close();
      pc = mic = cam = screen = videoTx = channel = call = shownLocal = null;
      remoteVideoMode = '';
      busy = false;
      audio.srcObject = remoteVideo.srcObject = localVideo.srcObject = null;
      if (document.fullscreenElement === stage) document.exitFullscreen?.().catch(() => {});
      panel.hidden = stage.hidden = true;
      panel.classList.remove('is-live');
      muteBtn.setAttribute('aria-pressed', 'false');
      muteBtn.querySelector('i').className = 'bi bi-mic-fill';
      if (callBtn) callBtn.disabled = false;
      if (videoBtn) videoBtn.disabled = false;
      if (message) window.showToast?.(message, 'info');
      poll(); // lấy dòng "Cuộc gọi thoại · ..." vừa được ghi vào cuộc trò chuyện
    }

    async function post(path, fields) {
      const res = await fetch(path, {
        method: 'POST', credentials: 'same-origin', body: new URLSearchParams(fields || {}),
        headers: { 'X-CSRFToken': csrf(), 'X-Requested-With': 'XMLHttpRequest' },
      });
      return { ok: res.ok, out: await res.json().catch(() => ({})) };
    }

    // Xin micro (và camera nếu là cuộc gọi video). Không mở được camera thì vẫn gọi được bằng tiếng.
    async function openMedia(withCamera) {
      let stream;
      try {
        stream = await navigator.mediaDevices.getUserMedia({ audio: true, video: withCamera ? CAMERA : false });
      } catch (e) {
        if (!withCamera) throw e;
        stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        window.showToast?.('Không mở được camera nên cuộc gọi chỉ có tiếng.', 'warning');
      }
      mic = stream.getAudioTracks()[0];
      cam = stream.getVideoTracks()[0] || null;
    }

    function createPeer() {
      pc = new RTCPeerConnection(ICE);
      pc.ontrack = e => {
        if (e.track.kind === 'audio') {
          audio.srcObject = new MediaStream([e.track]);
          audio.play?.().catch(() => {});
        } else {
          remoteVideo.srcObject = new MediaStream([e.track]);
        }
      };
      pc.ondatachannel = e => bindChannel(e.channel);
      pc.onconnectionstatechange = () => {
        if (!pc) return;
        if (pc.connectionState === 'connected') live();
        if (pc.connectionState === 'failed') hangUp('Không nối được cuộc gọi. Mạng của một trong hai bên có thể đang chặn kết nối trực tiếp.');
      };
    }

    // Đợi gom xong ICE (tối đa 3 giây) để SDP gửi đi đã chứa đủ địa chỉ
    function gathered() {
      return new Promise(resolve => {
        if (pc.iceGatheringState === 'complete') return resolve();
        const peer = pc;
        const done = () => { peer.removeEventListener('icegatheringstatechange', check); resolve(); };
        const check = () => { if (peer.iceGatheringState === 'complete') done(); };
        peer.addEventListener('icegatheringstatechange', check);
        setTimeout(done, 3000);
      });
    }

    function live() {
      if (ticker) return;
      startedAt = Date.now();
      panel.classList.add('is-live');
      const tick = () => {
        const s = Math.floor((Date.now() - startedAt) / 1000);
        show(data.partner_name, `Đang gọi · ${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`, { controls: true });
      };
      tick();
      ticker = setInterval(tick, 1000);
      tellPeer();
      renderStage();
    }

    // Theo dõi trạng thái trên máy chủ: bên kia trả lời, từ chối, kết thúc, hoặc hết giờ đổ chuông
    function watchState() {
      clearInterval(watch);
      watch = setInterval(async () => {
        if (!call) return;
        if (!log.isConnected) { hangUp(); return; } // đã rời trang chat giữa cuộc gọi
        try {
          const res = await fetch(url(call.id), { credentials: 'same-origin', headers: { 'X-Requested-With': 'XMLHttpRequest' } });
          if (!res.ok) return;
          const now = (await res.json()).call;
          if (!call || now.id !== call.id) return;
          if (now.status === 'active' && call.outgoing && now.answer && pc && !pc.currentRemoteDescription) {
            await pc.setRemoteDescription({ type: 'answer', sdp: now.answer });
            if (!ticker) show(data.partner_name, 'Đang kết nối...', { controls: true });
          }
          if (['ended', 'declined', 'missed'].includes(now.status)) {
            cleanup({ declined: call.outgoing ? `${data.partner_name} đã từ chối cuộc gọi.` : '', missed: call.outgoing ? `${data.partner_name} không trả lời.` : 'Cuộc gọi nhỡ.', ended: 'Cuộc gọi đã kết thúc.' }[now.status]);
          }
        } catch (e) { /* mất mạng tạm thời */ }
      }, 1500);
    }

    const mediaError = (e, doing) => e && e.name === 'NotAllowedError'
      ? `Bạn cần cho phép dùng micro để ${doing}.` : 'Không mở được micro.';

    async function dial(kind) {
      if (call || busy) return;
      busy = true;
      show(data.partner_name, kind === 'video' ? 'Đang xin quyền micro và camera...' : 'Đang xin quyền micro...', { end: 'Huỷ' });
      try {
        await openMedia(kind === 'video');
        if (!busy) { cleanup(); return; } // đã bấm Huỷ trong lúc trình duyệt hỏi quyền
        createPeer();
        pc.addTrack(mic, new MediaStream([mic]));
        videoTx = pc.addTransceiver('video', { direction: 'sendrecv' });
        if (cam) await videoTx.sender.replaceTrack(cam);
        bindChannel(pc.createDataChannel('state'));
        renderStage();
        await pc.setLocalDescription(await pc.createOffer());
        await gathered();
        if (!busy || !pc) { cleanup(); return; }
        const { ok, out } = await post(data.call_start_url, { offer: pc.localDescription.sdp, kind });
        if (!ok) { cleanup(); window.showToast?.(out.error || 'Chưa gọi được.', 'danger'); return; }
        if (!busy || !pc) { cleanup(); post(url(out.call.id, 'end/')); return; }
        call = out.call;
        show(data.partner_name, 'Đang đổ chuông...', { end: 'Huỷ' });
        watchState();
      } catch (e) {
        cleanup();
        window.showToast?.(mediaError(e, 'gọi'), 'danger');
      }
    }

    function ring(incoming) {
      if (call || busy) return;
      call = incoming;
      const video = incoming.kind === 'video';
      show(`${data.partner_name} đang gọi${video ? ' video' : ''}`, video ? 'Cuộc gọi video đến' : 'Cuộc gọi thoại đến', { accept: true, end: 'Từ chối' });
      watchState();
    }

    async function accept() {
      if (!call || call.outgoing || busy) return;
      busy = true;
      const mine = call;
      acceptBtn.hidden = true;
      status.textContent = 'Đang kết nối...';
      try {
        await openMedia(mine.kind === 'video');
        if (call !== mine) { // bên kia đã huỷ (hoặc mình bấm Từ chối) trong lúc trình duyệt hỏi quyền
          [mic, cam].forEach(track => track?.stop());
          mic = cam = null;
          busy = false;
          return;
        }
        createPeer();
        await pc.setRemoteDescription({ type: 'offer', sdp: mine.offer });
        for (const tx of pc.getTransceivers()) {
          const kind = tx.receiver.track.kind;
          if (kind === 'audio') {
            tx.direction = 'sendrecv';
            await tx.sender.replaceTrack(mic);
          } else if (kind === 'video') {
            videoTx = tx;
            tx.direction = 'sendrecv';
            if (cam) await tx.sender.replaceTrack(cam);
          }
        }
        renderStage();
        await pc.setLocalDescription(await pc.createAnswer());
        await gathered();
        if (call !== mine || !pc) return;
        const { ok, out } = await post(url(mine.id, 'answer/'), { answer: pc.localDescription.sdp });
        if (!ok) { cleanup(out.error || 'Cuộc gọi đã kết thúc.'); return; }
        if (!ticker && pc) show(data.partner_name, 'Đang kết nối...', { controls: true });
      } catch (e) {
        cleanup(mediaError(e, 'nghe máy'));
        post(url(mine.id, 'end/'));
      }
    }

    function hangUp(message) {
      const id = call && call.id;
      cleanup(typeof message === 'string' ? message : '');
      if (id) post(url(id, 'end/'));
    }

    async function toggleCamera() {
      if (!videoTx || !pc) return;
      try {
        if (cam) {
          cam.stop();
          cam = null;
          if (!screen) await videoTx.sender.replaceTrack(null);
        } else {
          const stream = await navigator.mediaDevices.getUserMedia({ video: CAMERA });
          if (!pc) { stream.getTracks().forEach(t => t.stop()); return; }
          cam = stream.getVideoTracks()[0];
          if (!screen) await videoTx.sender.replaceTrack(cam);
        }
      } catch (e) {
        window.showToast?.(e && e.name === 'NotAllowedError' ? 'Bạn cần cho phép dùng camera.' : 'Không mở được camera.', 'danger');
      }
      if (!pc) return;
      tellPeer();
      renderStage();
    }

    async function stopScreen() {
      if (!screen) return;
      screen.onended = null;
      screen.stop();
      screen = null;
      try { await videoTx?.sender.replaceTrack(cam); } catch (e) { /* cuộc gọi đã đóng */ }
      if (!pc) return;
      tellPeer();
      renderStage();
    }

    async function toggleScreen() {
      if (!videoTx || !pc || !canShareScreen) return;
      if (screen) { stopScreen(); return; }
      try {
        const stream = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: false });
        if (!pc) { stream.getTracks().forEach(t => t.stop()); return; }
        screen = stream.getVideoTracks()[0];
        screen.onended = stopScreen; // bấm "Dừng chia sẻ" trên thanh của trình duyệt
        await videoTx.sender.replaceTrack(screen);
        tellPeer();
        renderStage();
      } catch (e) {
        // Bấm Huỷ ở hộp chọn màn hình thì không báo lỗi
        if (e && !['NotAllowedError', 'AbortError'].includes(e.name)) window.showToast?.('Không chia sẻ được màn hình.', 'danger');
      }
    }

    callBtn?.addEventListener('click', () => dial('voice'));
    videoBtn?.addEventListener('click', () => dial('video'));
    acceptBtn.addEventListener('click', accept);
    endBtn.addEventListener('click', hangUp);
    cameraBtn.addEventListener('click', toggleCamera);
    screenBtn.addEventListener('click', toggleScreen);
    muteBtn.addEventListener('click', () => {
      if (!mic) return;
      mic.enabled = !mic.enabled;
      muteBtn.setAttribute('aria-pressed', String(!mic.enabled));
      muteBtn.querySelector('i').className = mic.enabled ? 'bi bi-mic-fill' : 'bi bi-mic-mute-fill';
    });
    document.getElementById('callFull')?.addEventListener('click', () => {
      if (document.fullscreenElement) document.exitFullscreen?.(); else stage.requestFullscreen?.().catch(() => {});
    });
    // Đóng tab giữa cuộc gọi: báo máy chủ để bên kia không phải chờ
    window.addEventListener('pagehide', () => {
      if (call) navigator.sendBeacon?.(url(call.id, 'end/'), new URLSearchParams({ csrfmiddlewaretoken: csrf() }));
    });
    return { ring };
  })();

  append(data.messages || []);
  cursor = lastId();
  showSeen();
  toBottom();
  // Ảnh tải xong làm khung dài ra: nếu đang ở cuối thì bám theo
  log.querySelectorAll('.chat-image img').forEach(img => {
    if (!img.complete) img.addEventListener('load', () => { if (nearBottom(img.height + 160)) toBottom(); });
  });
  timer = 0;
  schedule();
})();
