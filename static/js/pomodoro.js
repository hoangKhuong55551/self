/**
 * Life OS — đồng hồ Pomodoro
 *
 * Đồng hồ tính theo mốc kết thúc (endsAt) chứ không trừ dần mỗi giây: trình duyệt hãm setInterval ở tab
 * chạy nền nên kiểu trừ dần sẽ chạy chậm. Trạng thái nằm trong localStorage, nên tải lại trang hay ghé
 * trang khác rồi quay lại đồng hồ vẫn đúng. Chỉ phiên tập trung được gửi lên server; giờ nghỉ thì không.
 */
(function () {
  const page = document.getElementById('pomodoroPage');
  if (!page) return;

  const KEY = 'lifeos:pomodoro:v2';
  const MIN = Number(page.dataset.min) || 10;
  const MAX = Number(page.dataset.max) || 120;
  const SHORT_BREAK = 5, LONG_BREAK = 15, ROUNDS = 4;
  const CIRC = 2 * Math.PI * 54;
  const baseTitle = document.title;
  const $ = id => document.getElementById(id);
  const el = {
    card: $('pomoCard'), mode: $('pomoMode'), dots: $('pomoDots'), task: $('taskSelect'),
    bar: $('pomoBar'), time: $('timerDisplay'), hint: $('pomoHint'),
    start: $('startBtn'), reset: $('resetBtn'), skip: $('skipBtn'),
    presets: $('pomoPresets'), custom: $('customMinutes'),
    pending: $('pomoPending'), pendingText: $('pomoPendingText'), retry: $('pomoRetry'), discard: $('pomoDiscard'),
  };
  el.bar.style.strokeDasharray = CIRC;

  const toast = (msg, type, ms) => { if (window.showToast) window.showToast(msg, type, ms); };
  const hasTask = id => !!id && [...el.task.options].some(o => o.value === String(id));
  const taskTitle = id => {
    const opt = [...el.task.options].find(o => o.value === String(id));
    return opt ? opt.textContent.split(' · ')[0] : '';
  };

  // ── Trạng thái ──
  function fresh() {
    return { mode: 'focus', total: 25 * 60, left: 25 * 60, endsAt: null, taskId: '', focusMinutes: 25, round: 0, pending: null };
  }
  function read() {
    try {
      const s = JSON.parse(localStorage.getItem(KEY));
      if (s && (s.mode === 'focus' || s.mode === 'break') && s.total > 0) return Object.assign(fresh(), s);
    } catch (e) { /* dữ liệu hỏng hoặc trình duyệt chặn localStorage: dùng mặc định */ }
    return null;
  }
  function persist() {
    try { localStorage.setItem(KEY, JSON.stringify(state)); } catch (e) { /* vẫn chạy được trong phiên này */ }
  }

  let state = read() || fresh();
  // Task đã xong / bị xoá, hoặc trình duyệt này vừa đổi sang tài khoản khác: bỏ phiên đang dở
  if (state.taskId && !hasTask(state.taskId)) {
    const keep = state.pending;
    state = Object.assign(fresh(), { focusMinutes: state.focusMinutes, pending: keep });
    state.total = state.left = state.focusMinutes * 60;
  }
  const running = () => state.endsAt !== null;
  const remaining = () => running() ? Math.max(0, Math.ceil((state.endsAt - Date.now()) / 1000)) : state.left;

  // Mở từ link có ?task=…: ưu tiên task đó nếu đồng hồ đang rảnh
  if (el.task.value && !running() && state.mode === 'focus' && state.left === state.total) state.taskId = el.task.value;
  el.task.value = hasTask(state.taskId) ? state.taskId : '';

  // ── Hiển thị ──
  function render() {
    const rem = remaining();
    const text = String(Math.floor(rem / 60)).padStart(2, '0') + ':' + String(rem % 60).padStart(2, '0');
    const isBreak = state.mode === 'break';
    const paused = !running() && state.left < state.total;

    el.time.textContent = text;
    el.bar.style.strokeDashoffset = CIRC * (1 - rem / state.total);
    el.card.classList.toggle('pomo-break', isBreak);
    el.mode.className = 'badge px-3 py-2 ' + (isBreak ? 'bg-success-subtle text-success' : 'bg-primary-subtle text-primary');
    el.mode.innerHTML = isBreak ? '<i class="bi bi-cup-hot-fill me-1"></i>Nghỉ ngơi' : '<i class="bi bi-bullseye me-1"></i>Tập trung';
    el.hint.textContent = running() ? (isBreak ? 'Rời mắt khỏi màn hình một chút' : taskTitle(state.taskId))
      : paused ? 'Đang tạm dừng' : (isBreak ? 'Đến giờ nghỉ' : 'Sẵn sàng');

    el.start.querySelector('i').className = 'bi me-1 ' + (running() ? 'bi-pause-fill' : 'bi-play-fill');
    el.start.querySelector('span').textContent = running() ? 'Tạm dừng' : (paused ? 'Tiếp tục' : (isBreak ? 'Bắt đầu nghỉ' : 'Bắt đầu'));
    el.skip.hidden = !isBreak;
    el.reset.hidden = isBreak;
    el.task.disabled = running() && !isBreak;
    el.presets.hidden = isBreak;
    const locked = running() || paused;
    el.custom.disabled = locked;
    el.presets.querySelectorAll('button').forEach(b => {
      b.disabled = locked;
      b.classList.toggle('active', Number(b.dataset.minutes) === state.focusMinutes);
    });

    const lit = isBreak && state.round > 0 && state.round % ROUNDS === 0 ? ROUNDS : state.round % ROUNDS;
    [...el.dots.children].forEach((d, i) => d.classList.toggle('on', i < lit));

    document.title = running() ? `${text} · ${isBreak ? 'Nghỉ' : 'Tập trung'} | Life OS` : baseTitle;
    el.pending.hidden = !state.pending || saving;
    if (state.pending) el.pendingText.textContent = `Phiên ${state.pending.minutes} phút vừa xong chưa lưu được.`;
  }

  // ── Âm báo và thông báo ──
  let audio = null;
  function unlockAudio() {
    try {
      audio = audio || new (window.AudioContext || window.webkitAudioContext)();
      if (audio.state === 'suspended') audio.resume();
    } catch (e) { audio = null; }
  }
  function chime(up) {
    if (!audio) return;
    const notes = up ? [523, 659, 784] : [784, 659, 523];
    notes.forEach((freq, i) => {
      const osc = audio.createOscillator(), gain = audio.createGain();
      const at = audio.currentTime + i * 0.22;
      osc.frequency.value = freq;
      gain.gain.setValueAtTime(0.0001, at);
      gain.gain.exponentialRampToValueAtTime(0.25, at + 0.03);
      gain.gain.exponentialRampToValueAtTime(0.0001, at + 0.4);
      osc.connect(gain).connect(audio.destination);
      osc.start(at);
      osc.stop(at + 0.45);
    });
  }
  function notify(title, body) {
    if (document.visibilityState === 'visible' || !('Notification' in window) || Notification.permission !== 'granted') return;
    const opts = { body, tag: 'lifeos-pomodoro', icon: '/static/icons/icon-192.png' };
    try {
      new Notification(title, opts);
    } catch (e) {
      // Chrome trên Android chỉ cho hiện thông báo qua service worker
      if (navigator.serviceWorker) navigator.serviceWorker.ready.then(reg => reg.showNotification(title, opts)).catch(() => {});
    }
  }

  // ── Điều khiển ──
  function setFocusMinutes(minutes) {
    minutes = Math.round(Number(minutes));
    if (!minutes || minutes < MIN || minutes > MAX) {
      toast(`Chọn từ ${MIN} đến ${MAX} phút.`, 'warning');
      return;
    }
    state.focusMinutes = minutes;
    state.total = state.left = minutes * 60;
    persist();
    render();
  }

  function start() {
    if (state.mode === 'focus' && !hasTask(el.task.value)) {
      toast('Chọn một công việc trước khi bắt đầu.', 'warning');
      el.task.focus();
      return;
    }
    unlockAudio();
    state.taskId = el.task.value;
    state.endsAt = Date.now() + state.left * 1000;
    persist();
    render();
  }
  function pause() {
    state.left = remaining();
    state.endsAt = null;
    persist();
    render();
  }
  function toFocus() {
    state.mode = 'focus';
    state.total = state.left = state.focusMinutes * 60;
    state.endsAt = null;
  }
  function reset() {
    if (state.mode === 'focus' && state.left < state.total || running()) {
      if (!confirm('Đặt lại đồng hồ? Phiên đang dở sẽ không được ghi.')) return;
    }
    toFocus();
    persist();
    render();
  }

  function complete() {
    // Tab khác có thể đã xử lý phiên này rồi: lấy trạng thái mới nhất trước khi làm gì
    const stored = read();
    if (stored && stored.endsAt !== state.endsAt) { state = stored; render(); return; }

    const live = Date.now() - state.endsAt < 60000;   // vừa hết giờ, hay hết từ lúc trang đang đóng?
    if (state.mode === 'focus') {
      const minutes = Math.round(state.total / 60);
      state.round += 1;
      state.pending = { taskId: state.taskId, minutes };
      const long = state.round % ROUNDS === 0;
      state.mode = 'break';
      state.total = state.left = (long ? LONG_BREAK : SHORT_BREAK) * 60;
      state.endsAt = live ? Date.now() + state.left * 1000 : null;   // tự chạy giờ nghỉ
      persist();
      render();
      chime(true);
      notify('Xong một phiên tập trung 🍅', `${minutes} phút cho "${taskTitle(state.pending.taskId)}". Nghỉ ${long ? LONG_BREAK : SHORT_BREAK} phút nhé.`);
      save();
    } else {
      toFocus();
      persist();
      render();
      if (live) {
        chime(false);
        notify('Hết giờ nghỉ', 'Sẵn sàng cho phiên tập trung tiếp theo.');
        toast('Hết giờ nghỉ. Bấm Bắt đầu cho phiên tiếp theo.', 'info', 8000);
      }
    }
  }

  // ── Lưu phiên ──
  let saving = false;
  async function save() {
    if (!state.pending || saving) return;
    const job = state.pending;
    saving = true;
    render();
    const body = new FormData();
    body.append('task_id', job.taskId);
    body.append('duration_minutes', job.minutes);
    try {
      const res = await fetch(page.dataset.saveUrl, {
        method: 'POST', body, credentials: 'same-origin', headers: { 'X-CSRFToken': page.dataset.csrf },
      });
      const type = res.headers.get('Content-Type') || '';
      const data = type.includes('json') ? await res.json() : null;
      if (res.ok && data && data.success) {
        state.pending = null;
        toast(`Đã ghi ${job.minutes} phút tập trung, +${data.xp_awarded} XP.`, 'success', 6000);
        refreshSide();
      } else if (data && data.error) {
        state.pending = null;          // server từ chối hẳn: thử lại cũng vô ích
        toast(data.error, 'danger', 8000);
      } else if (res.status === 404) {
        state.pending = null;
        toast('Công việc này không còn nữa nên phiên không được ghi.', 'danger', 8000);
      } else {
        toast('Chưa lưu được phiên vừa xong. Bấm "Lưu lại" để thử lần nữa.', 'warning', 8000);
      }
    } catch (e) {
      toast('Mất kết nối: phiên vừa xong chưa được lưu. Bấm "Lưu lại" khi có mạng.', 'warning', 8000);
    }
    saving = false;
    persist();
    render();
  }

  // Lấy lại số liệu, biểu đồ và lịch sử mà không tải lại trang (đồng hồ nghỉ đang chạy)
  async function refreshSide() {
    try {
      const res = await fetch(location.href, { credentials: 'same-origin' });
      if (!res.ok) return;
      const doc = new DOMParser().parseFromString(await res.text(), 'text/html');
      const side = doc.getElementById('focusSide');
      if (side) $('focusSide').innerHTML = side.innerHTML;
      const tasks = doc.getElementById('taskSelect');
      if (tasks) {
        const keep = el.task.value;
        el.task.innerHTML = tasks.innerHTML;
        el.task.value = hasTask(keep) ? keep : '';
      }
    } catch (e) { /* số liệu sẽ đúng ở lần tải trang sau */ }
  }

  // ── Sự kiện ──
  el.start.addEventListener('click', () => running() ? pause() : start());
  el.reset.addEventListener('click', reset);
  el.skip.addEventListener('click', () => { toFocus(); persist(); render(); });
  el.retry.addEventListener('click', save);
  el.discard.addEventListener('click', () => { state.pending = null; persist(); render(); });
  el.task.addEventListener('change', () => { state.taskId = el.task.value; persist(); render(); });
  el.presets.addEventListener('click', e => {
    const btn = e.target.closest('button[data-minutes]');
    if (btn) { el.custom.value = ''; setFocusMinutes(btn.dataset.minutes); }
  });
  el.custom.addEventListener('change', () => { if (el.custom.value) setFocusMinutes(el.custom.value); });
  document.addEventListener('keydown', e => {
    if (e.code !== 'Space' || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.target.closest('input, select, textarea, button, a, [contenteditable]') || document.querySelector('.modal.show')) return;
    e.preventDefault();
    running() ? pause() : start();
  });
  window.addEventListener('storage', e => {
    if (e.key !== KEY) return;
    const stored = read();
    if (stored) { state = stored; if (hasTask(state.taskId)) el.task.value = state.taskId; render(); }
  });

  function tick() {
    if (running() && remaining() === 0) complete();
    else if (running()) render();
  }
  document.addEventListener('visibilitychange', tick);
  setInterval(tick, 250);

  if (![15, 25, 50].includes(state.focusMinutes)) el.custom.value = state.focusMinutes;
  render();
  tick();
  if (state.pending) save();   // phiên xong ở lần mở trước mà chưa lưu được
})();
