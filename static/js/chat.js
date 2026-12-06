/**
 * Life OS — trang trò chuyện.
 * Máy chủ chạy WSGI (không có WebSocket) nên trang hỏi tin mới định kỳ: 3 giây một lần khi đang
 * trò chuyện, thưa dần khi không ai nhắn, và dừng hẳn khi tab bị ẩn.
 */
(function () {
  const dataEl = document.getElementById('chatData');
  const log = document.getElementById('chatLog');
  if (!dataEl || !log) return;

  const data = JSON.parse(dataEl.textContent);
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
  let timer = null;
  let polling = false;
  let lastActivity = Date.now();

  const ids = () => [...log.querySelectorAll('.chat-msg[data-id]')].map(el => Number(el.dataset.id));
  const lastId = () => Math.max(0, ...ids());
  const firstId = () => Math.min(...ids());
  const nearBottom = (slack = 120) => log.scrollHeight - log.scrollTop - log.clientHeight < slack;
  const toBottom = () => { log.scrollTop = log.scrollHeight; };

  function bubble(m) {
    const row = document.createElement('div');
    row.className = 'chat-msg' + (m.mine ? ' is-mine' : '');
    row.dataset.id = m.id;
    const body = document.createElement('div');
    body.className = 'chat-bubble';
    // Chỉ dùng textContent / thuộc tính: nội dung và tên file của người khác không bao giờ thành HTML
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
    if (m.body) {
      const text = document.createElement('div');
      text.className = 'chat-text';
      text.textContent = m.body;
      body.append(text);
    }
    const time = document.createElement('span');
    time.className = 'chat-time';
    time.textContent = m.time;
    row.append(body, time);
    return row;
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
    document.querySelector('.chat-hint')?.remove();
    const note = document.createElement('div');
    note.className = 'chat-closed';
    note.textContent = 'Hai bạn không còn là bạn bè nên không nhắn tiếp được.';
    form.after(note);
  }

  async function poll() {
    if (polling || document.hidden) return;
    polling = true;
    try {
      const res = await fetch(`${data.messages_url}?after=${cursor}`, {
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

  async function send() {
    const body = input.value.trim();
    if (!body && !pending || sendBtn.disabled) return;
    sendBtn.disabled = true;
    try {
      const payload = new FormData();
      payload.append('body', body);
      if (pending) payload.append('file', pending, pending.name);
      const res = await fetch(data.send_url, {
        method: 'POST', credentials: 'same-origin',
        headers: { 'X-CSRFToken': csrf(), 'X-Requested-With': 'XMLHttpRequest' },
        body: payload,
      });
      const out = await res.json().catch(() => ({}));
      if (!res.ok || !out.ok) {
        window.showToast?.(out.error || 'Chưa gửi được tin nhắn, thử lại nhé.', 'danger');
        return;
      }
      input.value = '';
      attach(null);
      grow();
      append([out.message]);
      showSeen();
      toBottom();
      lastActivity = Date.now();
      schedule();
    } catch (e) {
      window.showToast?.('Mất kết nối, tin nhắn chưa được gửi.', 'danger');
    } finally {
      sendBtn.disabled = false;
      input.focus();
    }
  }

  if (form && input) {
    form.addEventListener('submit', e => { e.preventDefault(); send(); });
    input.addEventListener('input', grow);
    input.addEventListener('keydown', e => {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
    });
  }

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

  // ── Gọi thoại (WebRTC) ──
  // Âm thanh đi thẳng giữa hai trình duyệt. Máy chủ chỉ chuyển offer / answer; mỗi bên đợi gom xong
  // địa chỉ mạng (ICE) rồi mới gửi nên không cần kênh riêng cho từng candidate.
  window.LifeCall = (function () {
    const panel = document.getElementById('callPanel');
    const callBtn = document.getElementById('callBtn');
    if (!panel || !window.RTCPeerConnection || !navigator.mediaDevices?.getUserMedia) {
      if (callBtn) callBtn.hidden = true; // trình duyệt không hỗ trợ, hoặc trang không chạy trên https
      return { ring() {} };
    }
    const title = document.getElementById('callTitle');
    const status = document.getElementById('callStatus');
    const acceptBtn = document.getElementById('callAccept');
    const muteBtn = document.getElementById('callMute');
    const endBtn = document.getElementById('callEnd');
    const endLabel = document.getElementById('callEndLabel');
    const audio = document.getElementById('callAudio');
    const ICE = { iceServers: [{ urls: ['stun:stun.l.google.com:19302', 'stun:stun1.l.google.com:19302'] }] };

    let call = null;      // {id, status, outgoing, offer, answer}
    let pc = null, stream = null, watch = null, clock = null, startedAt = 0;
    const url = (id, action = '') => data.call_url.replace('__id__', id) + action;

    function show(heading, text, { accept = false, mute = false, end = 'Kết thúc' } = {}) {
      panel.hidden = false;
      title.textContent = heading;
      status.textContent = text;
      acceptBtn.hidden = !accept;
      muteBtn.hidden = !mute;
      endLabel.textContent = end;
      if (callBtn) callBtn.disabled = true;
    }

    function cleanup(message) {
      clearInterval(watch); clearInterval(clock);
      watch = clock = null;
      stream?.getTracks().forEach(t => t.stop());
      pc?.close();
      pc = stream = call = null;
      audio.srcObject = null;
      panel.hidden = true;
      panel.classList.remove('is-live');
      if (callBtn) callBtn.disabled = false;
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

    async function connect() {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      pc = new RTCPeerConnection(ICE);
      stream.getTracks().forEach(t => pc.addTrack(t, stream));
      pc.ontrack = e => { audio.srcObject = e.streams[0]; audio.play?.().catch(() => {}); };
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
        const done = () => { pc.removeEventListener('icegatheringstatechange', check); resolve(); };
        const check = () => { if (pc.iceGatheringState === 'complete') done(); };
        pc.addEventListener('icegatheringstatechange', check);
        setTimeout(done, 3000);
      });
    }

    function live() {
      if (clock) return;
      startedAt = Date.now();
      panel.classList.add('is-live');
      const tick = () => {
        const s = Math.floor((Date.now() - startedAt) / 1000);
        show(data.partner_name, `Đang gọi · ${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`, { mute: true });
      };
      tick();
      clock = setInterval(tick, 1000);
    }

    // Theo dõi trạng thái trên máy chủ: bên kia trả lời, từ chối, kết thúc, hoặc hết giờ đổ chuông
    function watchState() {
      clearInterval(watch);
      watch = setInterval(async () => {
        if (!call) return;
        try {
          const res = await fetch(url(call.id), { credentials: 'same-origin', headers: { 'X-Requested-With': 'XMLHttpRequest' } });
          if (!res.ok) return;
          const now = (await res.json()).call;
          if (!call || now.id !== call.id) return;
          if (now.status === 'active' && call.outgoing && now.answer && pc && !pc.currentRemoteDescription) {
            await pc.setRemoteDescription({ type: 'answer', sdp: now.answer });
            show(data.partner_name, 'Đang kết nối...', { mute: true });
          }
          if (['ended', 'declined', 'missed'].includes(now.status)) {
            cleanup({ declined: call.outgoing ? `${data.partner_name} đã từ chối cuộc gọi.` : '', missed: call.outgoing ? `${data.partner_name} không trả lời.` : 'Cuộc gọi nhỡ.', ended: 'Cuộc gọi đã kết thúc.' }[now.status]);
          }
        } catch (e) { /* mất mạng tạm thời */ }
      }, 1500);
    }

    async function dial() {
      if (call) return;
      show(data.partner_name, 'Đang xin quyền micro...', { end: 'Huỷ' });
      try {
        await connect();
        await pc.setLocalDescription(await pc.createOffer());
        await gathered();
        const { ok, out } = await post(data.call_start_url, { offer: pc.localDescription.sdp });
        if (!ok) { cleanup(); window.showToast?.(out.error || 'Chưa gọi được.', 'danger'); return; }
        call = out.call;
        show(data.partner_name, 'Đang đổ chuông...', { end: 'Huỷ' });
        watchState();
      } catch (e) {
        cleanup();
        window.showToast?.(e && e.name === 'NotAllowedError' ? 'Bạn cần cho phép dùng micro để gọi.' : 'Không mở được micro.', 'danger');
      }
    }

    function ring(incoming) {
      if (call) return;
      call = incoming;
      show(`${data.partner_name} đang gọi`, 'Cuộc gọi thoại đến', { accept: true, end: 'Từ chối' });
      watchState();
    }

    async function accept() {
      if (!call || call.outgoing) return;
      acceptBtn.hidden = true;
      status.textContent = 'Đang kết nối...';
      try {
        await connect();
        await pc.setRemoteDescription({ type: 'offer', sdp: call.offer });
        await pc.setLocalDescription(await pc.createAnswer());
        await gathered();
        const { ok, out } = await post(url(call.id, 'answer/'), { answer: pc.localDescription.sdp });
        if (!ok) { cleanup(out.error || 'Cuộc gọi đã kết thúc.'); return; }
        endLabel.textContent = 'Kết thúc';
        muteBtn.hidden = false;
      } catch (e) {
        const id = call && call.id;
        cleanup(e && e.name === 'NotAllowedError' ? 'Bạn cần cho phép dùng micro để nghe máy.' : 'Không mở được micro.');
        if (id) post(url(id, 'end/'));
      }
    }

    function hangUp(message) {
      const id = call && call.id;
      cleanup(typeof message === 'string' ? message : '');
      if (id) post(url(id, 'end/'));
    }

    callBtn?.addEventListener('click', dial);
    acceptBtn.addEventListener('click', accept);
    endBtn.addEventListener('click', hangUp);
    muteBtn.addEventListener('click', () => {
      const track = stream?.getAudioTracks()[0];
      if (!track) return;
      track.enabled = !track.enabled;
      muteBtn.setAttribute('aria-pressed', String(!track.enabled));
      muteBtn.querySelector('i').className = track.enabled ? 'bi bi-mic-fill' : 'bi bi-mic-mute-fill';
    });
    // Đóng tab giữa cuộc gọi: báo máy chủ để bên kia không phải chờ
    window.addEventListener('pagehide', () => {
      if (call) navigator.sendBeacon?.(url(call.id, 'end/'), new URLSearchParams({ csrfmiddlewaretoken: csrf() }));
    });
    return { ring };
  })();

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
