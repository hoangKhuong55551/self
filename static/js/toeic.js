/* Life OS · Luyện thi TOEIC: giọng đọc, bài tập ngữ pháp, thẻ từ, ôn từ, luyện Part, chép chính tả, luyện phát âm, đề thi. */
(function () {
  'use strict';

  // Trang được nav.js thay nội dung mà không tải lại: dọn phiên cũ trước khi khởi tạo phiên mới.
  if (window.__toeicCleanup) window.__toeicCleanup();
  const cleanups = [];
  window.__toeicCleanup = function () {
    cleanups.splice(0).forEach(fn => { try { fn(); } catch (e) { /* bỏ qua */ } });
    if (window.__toeicAudio) { window.__toeicAudio.pause(); window.__toeicAudio = null; }
    if ('speechSynthesis' in window) window.speechSynthesis.cancel();
  };

  const LETTERS = 'ABCD';
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const rich = s => esc(s).replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>').replace(/(?<![*\w])\*(?!\s)([^*\n]+?)(?<!\s)\*(?![*\w])/g, '<em>$1</em>').replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/_{3,}/g, '<span class="tq-blank"></span>').replace(/\n/g, '<br>');
  const docText = (s, first) => esc(s).replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/\[(\d)\]/g, (m, d) => `<span class="tq-slot">${first ? first + Number(d) - 1 : d}</span>`);
  const norm = s => String(s || '').toLowerCase().replace(/[’‘]/g, "'").replace(/[^\p{L}\p{N}'\- ]+/gu, ' ').replace(/\s+/g, ' ').trim();
  const readData = id => { const n = document.getElementById(id); return n ? JSON.parse(n.textContent) : null; };
  const csrf = () => (document.querySelector('meta[name="csrf-token"]') || {}).content || '';
  const post = (url, data, keepalive) => fetch(url, {
    method: 'POST', credentials: 'same-origin', keepalive: !!keepalive,
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf(), 'X-Requested-With': 'XMLHttpRequest' },
    body: JSON.stringify(data),
  }).then(r => r.json());
  const toast = (msg, type) => { if (typeof window.showToast === 'function') window.showToast(msg, type || 'success'); };
  const mmss = t => { t = Math.max(0, Math.round(t)); const h = Math.floor(t / 3600), m = Math.floor(t % 3600 / 60), s = t % 60; return (h ? h + ':' + String(m).padStart(2, '0') : m) + ':' + String(s).padStart(2, '0'); };
  const shuffle = a => { a = a.slice(); for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; } return a; };
  const store = {
    get(k) { try { return JSON.parse(localStorage.getItem(k)); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* đầy bộ nhớ hoặc bị chặn */ } },
    del(k) { try { localStorage.removeItem(k); } catch (e) { /* bỏ qua */ } },
  };

  // ── Giọng đọc của trình duyệt ──────────────────────────────
  const speech = {
    ok: 'speechSynthesis' in window && 'SpeechSynthesisUtterance' in window,
    seq: 0, rate: 1, voices: [],
    load() {
      if (!this.ok) return;
      const all = window.speechSynthesis.getVoices().filter(v => /^en[-_]/i.test(v.lang));
      const rank = v => (/en[-_]US/i.test(v.lang) ? 0 : /en[-_]GB/i.test(v.lang) ? 1 : 2) + (/natural|online|google|neural/i.test(v.name) ? -1 : 0);
      this.voices = all.sort((a, b) => rank(a) - rank(b));
      const male = /\b(david|mark|guy|ryan|daniel|george|james|alex|fred|tom|christopher|eric|brian|andrew|william|liam|thomas|male)\b/i;
      this.male = this.voices.filter(v => male.test(v.name) && !/female/i.test(v.name));
      this.female = this.voices.filter(v => !male.test(v.name) || /female/i.test(v.name));
    },
    voiceFor(s) {
      const m = /^M/.test(s), second = /2$/.test(s), pool = m ? this.male : this.female;
      let voice = pool && pool.length ? pool[second ? Math.min(1, pool.length - 1) : 0] : this.voices[0];
      let pitch = 1;
      if (!pool || !pool.length) pitch = m ? 0.7 : 1.25;          // máy chỉ có một loại giọng: đổi cao độ để phân biệt
      else if (second && pool.length < 2) pitch = m ? 0.8 : 1.3;
      return { voice, pitch };
    },
    split(text) { return (String(text).match(/[^.!?]+[.!?]+["')\]]*|[^.!?]+$/g) || [text]).map(t => t.trim()).filter(Boolean); },
    // lines: [{s: 'M'|'W'|'M2'|'W2', text, gap}]
    speak(lines, onend) {
      if (!this.ok) { if (onend) onend(false); return; }
      if (!this.voices.length) this.load();
      const id = ++this.seq, queue = [];
      lines.forEach(line => this.split(line.text).forEach((t, i, arr) => queue.push({ s: line.s, text: t, gap: i === arr.length - 1 ? (line.gap || 450) : 80 })));
      const next = () => {
        if (id !== this.seq) return;
        const item = queue.shift();
        if (!item) { if (onend) onend(true); return; }
        const u = new SpeechSynthesisUtterance(item.text), v = this.voiceFor(item.s);
        if (v.voice) u.voice = v.voice;
        u.lang = (v.voice && v.voice.lang) || 'en-US';
        u.pitch = v.pitch; u.rate = this.rate;
        let done = false;
        const go = () => { if (done) return; done = true; clearTimeout(guard); setTimeout(next, item.gap); };
        // Có trình duyệt thỉnh thoảng không báo "đọc xong": tự đi tiếp sau thời lượng ước tính
        const guard = setTimeout(go, 4000 + item.text.length * 110 / this.rate);
        u.onend = go; u.onerror = go;
        window.speechSynthesis.speak(u);
      };
      window.speechSynthesis.cancel();
      setTimeout(next, 60);
    },
    stop() { this.seq++; if (this.ok) window.speechSynthesis.cancel(); },
  };
  if (speech.ok) {
    speech.load();
    window.speechSynthesis.onvoiceschanged = () => speech.load();
  }
  // Có file MP3 thu sẵn (`src`) thì phát file, không thì đọc bằng giọng của trình duyệt
  const sayWord = (text, src) => sound.play([{ s: 'W', text, src: src || '', gap: 0 }]);
  const sayExample = (text, src) => sound.play([{ s: 'M', text, src: src || '', gap: 0 }]);

  // ── Phát âm thanh: file MP3 thu sẵn nếu có đủ, không thì giọng đọc của trình duyệt ──
  // lines: [{s, text, gap, src}]; opts: {rate, shadow: chừa khoảng lặng sau mỗi câu để nói theo}
  const sound = {
    seq: 0, rate: 1,
    base() { const n = document.querySelector('[data-audio]'); return n ? n.dataset.audio : ''; },
    recorded(lines) { return lines.length > 0 && lines.every(l => l.src) && !!this.base(); },
    get ok() { return speech.ok || !!this.base(); },
    play(lines, onend, opts) {
      opts = opts || {};
      this.stop();
      const rate = opts.rate || this.rate;
      if (!lines.length) { if (onend) onend(true); return; }
      if (!this.recorded(lines)) {
        const keep = speech.rate;
        speech.rate = rate;
        speech.speak(lines.map(l => ({ s: l.s, text: l.text, gap: l.gap })), onend);
        speech.rate = keep;
        return;
      }
      const id = ++this.seq, base = this.base();
      let i = 0;
      const next = () => {
        if (id !== this.seq) return;
        const line = lines[i++];
        if (!line) { window.__toeicAudio = null; if (onend) onend(true); return; }
        const a = new Audio(base + line.src);
        window.__toeicAudio = a;
        a.playbackRate = rate;
        let done = false;
        const go = () => {
          if (done || id !== this.seq) return;
          done = true;
          const pause = opts.shadow ? Math.max(1200, (a.duration || 2) * 1300 / rate) : (line.gap || 0);
          setTimeout(next, pause);
        };
        a.onended = go; a.onerror = go;
        const started = a.play();
        if (started && started.catch) started.catch(go);
        if (lines[i]) { const ahead = new Audio(); ahead.preload = 'auto'; ahead.src = base + lines[i].src; }
      };
      next();
    },
    stop() { this.seq++; if (window.__toeicAudio) { window.__toeicAudio.pause(); window.__toeicAudio = null; } speech.stop(); },
  };
  const linesOf = (g, index) => (g.lines && g.lines.length ? g.lines : audioLines(g, index));
  const isLetterClip = l => /^[A-D]\.$/.test(l.text);

  // Lời đọc của một group theo từng Part
  function audioLines(g, index) {
    const a = index % 2 ? 'M' : 'W', b = index % 2 ? 'W' : 'M';
    if (g.part === 1) return g.questions[0].options.map((o, i) => ({ s: a, text: `${LETTERS[i]}. ${o}`, gap: 900 }));
    if (g.part === 2) {
      const q = g.questions[0];
      return [{ s: a, text: q.q, gap: 900 }].concat(q.options.map((o, i) => ({ s: b, text: `${LETTERS[i]}. ${o}`, gap: 800 })));
    }
    return g.audio || [];
  }
  const isListening = g => g.part >= 1 && g.part <= 4;

  // ── Hiển thị một group câu hỏi (dùng chung cho luyện Part và đề thi) ──
  // state: {answers: {n: idx}}, opts: {reveal: hiện đáp án + lời giải, locked: không cho đổi}
  function groupHtml(g, state, opts) {
    const hideText = (g.part === 1 || g.part === 2) && !opts.reveal;
    let html = '';
    if (g.title) html += `<div class="tq-group-title">${esc(g.title)}</div>`;
    if (g.image) html += `<div class="tq-photo"><img src="${esc(opts.imageBase + g.image)}" alt="${esc(opts.reveal ? g.image_alt : 'Hình của câu ' + g.first)}"></div>`;
    if (g.docs && g.docs.length) {
      html += '<div class="tq-docs">' + g.docs.map(d => `<article class="tq-doc"><header><span class="tq-doc-kind">${esc(d.kind)}</span>${d.title ? `<span class="tq-doc-title">${esc(d.title)}</span>` : ''}</header><div class="tq-doc-text">${docText(d.text, g.part === 6 ? g.first : 0)}</div></article>`).join('') + '</div>';
    }
    if (opts.reveal && isListening(g)) {
      const all = linesOf(g, 0), who = { M: 'Nam', W: 'Nữ', M2: 'Nam 2', W2: 'Nữ 2' };
      const rows = g.part >= 3 ? all.map((l, k) => `<p><button type="button" class="tq-word-say d-inline-flex me-1" data-act="line" data-line="${k}" aria-label="Nghe lại câu này"><i class="bi bi-volume-up"></i></button><b>${who[l.s] || l.s}:</b> ${esc(l.text)}</p>`).join('') : '';
      const tools = `<div class="tq-script-tools"><button type="button" class="btn btn-sm btn-outline-secondary" data-act="shadow" title="Phát từng câu rồi dừng để bạn nói theo"><i class="bi bi-mic me-1"></i>Nói đuổi từng câu</button>${opts.dictation && g.ref ? `<a class="btn btn-sm btn-outline-secondary" href="${esc(opts.dictation.replace('REF', g.ref))}"><i class="bi bi-keyboard me-1"></i>Chép chính tả đoạn này</a>` : ''}</div>`;
      html += `<details class="tq-script" open><summary>${g.part >= 3 ? 'Lời thoại' : 'Luyện lại đoạn nghe'}</summary>${tools}${rows}</details>`;
    }
    html += '<div class="tq-questions">' + g.questions.map(q => {
      const chosen = state.answers[q.n];
      let head = `<span class="tq-qn">${q.n}</span>`;
      if (g.part === 2) head += hideText ? '<span class="text-dim">Nghe câu hỏi và chọn câu đáp.</span>' : `<span>${esc(q.q)}</span>`;
      else if (g.part === 1) head += hideText ? '<span class="text-dim">Chọn câu mô tả đúng nhất.</span>' : '<span class="text-dim">Bốn câu mô tả:</span>';
      else if (g.part === 6) head += `<span class="text-dim">Chỗ trống số ${q.n}</span>`;
      else head += `<span>${rich(q.q)}</span>`;
      if (opts.flag) head += `<button type="button" class="tq-flag" data-flag="${q.n}" aria-pressed="${!!(state.unsure || {})[q.n]}"><i class="bi bi-flag me-1"></i>Chưa chắc</button>`;
      const options = q.options.map((o, i) => {
        let cls = 'tq-option';
        if (chosen === i) cls += ' is-chosen';
        if (opts.reveal) {
          if (i === q.answer) cls += ' is-correct';
          else if (chosen === i) cls += ' is-wrong';
        }
        return `<button type="button" class="${cls}" data-n="${q.n}" data-i="${i}" ${opts.reveal || opts.locked ? 'disabled' : ''}><span class="tq-letter">${LETTERS[i]}</span><span class="tq-option-text">${hideText ? '' : esc(o)}</span></button>`;
      }).join('');
      let foot = '';
      if (opts.reveal) {
        const ok = chosen === q.answer;
        foot = `<div class="tq-explain ${ok ? 'is-ok' : 'is-bad'}"><div class="fw-semibold mb-1">${ok ? '<i class="bi bi-check-circle-fill me-1"></i>Chính xác' : chosen == null ? '<i class="bi bi-dash-circle me-1"></i>Chưa trả lời' : '<i class="bi bi-x-circle-fill me-1"></i>Chưa đúng'} · Đáp án: ${LETTERS[q.answer]}</div>${rich(q.explain)}</div>`;
      }
      return `<div class="tq-question ${hideText ? 'is-compact' : ''}"><div class="tq-qhead">${head}</div><div class="tq-options ${hideText ? 'is-letters' : ''}">${options}</div>${foot}</div>`;
    }).join('') + '</div>';
    return html;
  }

  function audioBar(replay) {
    if (!sound.ok) return '<div class="alert alert-warning small mb-3">Trình duyệt này không có giọng đọc tiếng Anh. Hãy dùng Chrome hoặc Edge để luyện nghe.</div>';
    return `<div class="tq-audio"><button type="button" class="btn btn-primary btn-sm" data-act="play"><i class="bi bi-play-fill me-1"></i>${replay ? 'Nghe' : 'Phát'}</button>
      <button type="button" class="btn btn-outline-secondary btn-sm" data-act="stop" title="Dừng"><i class="bi bi-stop-fill"></i></button>
      <label class="small text-dim ms-auto d-flex align-items-center gap-2">Tốc độ
        <select class="form-select form-select-sm" data-act="rate" style="width:auto"><option value="0.75">0.75×</option><option value="0.9">0.9×</option><option value="1" selected>1×</option><option value="1.15">1.15×</option></select></label>
      <span class="tq-audio-state small text-dim" data-role="audio-state"></span></div>`;
  }

  // ── Luyện từng Part ────────────────────────────────────────
  function initPlayer(root) {
    const groups = readData('toeicData'), imageBase = root.dataset.images, started = Date.now();
    const state = { answers: {}, index: 0, checked: {} }, refs = readData('toeicRefs');
    // Thời gian suy nghĩ của từng group: chỉ tính tới lúc bấm Kiểm tra
    const spent = groups.map(() => 0);
    let since = Date.now();
    const flush = () => { if (!state.checked[state.index]) spent[state.index] += (Date.now() - since) / 1000; since = Date.now(); };
    const body = root.querySelector('[data-role="body"]'), bar = root.querySelector('[data-role="progress"]');
    const total = groups.reduce((n, g) => n + g.questions.length, 0);

    function render() {
      const g = groups[state.index], reveal = !!state.checked[state.index], listening = isListening(g);
      const answered = g.questions.every(q => state.answers[q.n] != null);
      const last = state.index === groups.length - 1;
      bar.style.width = (Object.keys(state.checked).length / groups.length * 100) + '%';
      root.querySelector('[data-role="count"]').textContent = `${g.first === g.questions[g.questions.length - 1].n ? 'Câu ' + g.first : 'Câu ' + g.first + '–' + g.questions[g.questions.length - 1].n} / ${total}`;
      body.innerHTML = (listening ? audioBar(true) : '') + groupHtml(g, state, { reveal, imageBase, dictation: root.dataset.dictation }) +
        `<div class="tq-actions">
          <button type="button" class="btn btn-outline-secondary" data-act="prev" ${state.index ? '' : 'disabled'}><i class="bi bi-arrow-left"></i></button>
          ${reveal ? `<button type="button" class="btn btn-primary px-4" data-act="next">${last ? 'Xem kết quả' : 'Tiếp theo'} <i class="bi bi-arrow-right ms-1"></i></button>`
            : `<button type="button" class="btn btn-primary px-4" data-act="check" ${answered ? '' : 'disabled'}>Kiểm tra</button>`}
        </div>`;
      const rate = body.querySelector('[data-act="rate"]');
      if (rate) rate.value = String(sound.rate);
    }
    function play(lines, opts) {
      const stateEl = body.querySelector('[data-role="audio-state"]');
      if (stateEl) stateEl.textContent = opts && opts.shadow ? 'Nghe rồi nói theo…' : 'Đang phát…';
      sound.play(lines || linesOf(groups[state.index], state.index), () => { const s = body.querySelector('[data-role="audio-state"]'); if (s) s.textContent = ''; }, opts);
    }
    function finish() {
      sound.stop();
      body.innerHTML = '<div class="text-center py-5 text-muted">Đang lưu kết quả…</div>';
      const times = {};
      groups.forEach((g, k) => g.questions.forEach(q => { times[q.n] = Math.round(spent[k] / g.questions.length * 10) / 10; }));
      post(root.dataset.submit, { answers: state.answers, seconds: Math.round((Date.now() - started) / 1000), times, refs: refs || undefined, title: root.dataset.title || undefined })
        .then(d => { if (d.ok) location.href = d.url; else throw new Error(); })
        .catch(() => { toast('Không lưu được kết quả, kiểm tra kết nối rồi thử lại.', 'danger'); render(); });
    }
    root.addEventListener('click', e => {
      const btn = e.target.closest('button');
      if (!btn || !root.contains(btn)) return;
      if (btn.classList.contains('tq-option')) {
        state.answers[Number(btn.dataset.n)] = Number(btn.dataset.i);
        render();
        return;
      }
      const act = btn.dataset.act;
      if (act === 'play') play();
      else if (act === 'stop') sound.stop();
      else if (act === 'line') play([linesOf(groups[state.index], state.index)[Number(btn.dataset.line)]]);
      else if (act === 'shadow') play(linesOf(groups[state.index], state.index).filter(l => !isLetterClip(l)), { shadow: true });
      else if (act === 'check') { sound.stop(); flush(); state.checked[state.index] = true; render(); }
      else if (act === 'prev') { sound.stop(); flush(); state.index--; render(); }
      else if (act === 'next') {
        sound.stop(); flush();
        if (state.index === groups.length - 1) finish();
        else { state.index++; render(); window.scrollTo({ top: root.offsetTop - 80, behavior: 'smooth' }); }
      }
    });
    root.addEventListener('change', e => { if (e.target.dataset.act === 'rate') sound.rate = Number(e.target.value); });
    cleanups.push(() => sound.stop());
    render();
  }

  // ── Đề thi thử ─────────────────────────────────────────────
  function initTest(root) {
    const groups = readData('toeicData'), imageBase = root.dataset.images, mode = root.dataset.mode;
    const key = `toeic-test-${root.dataset.test}-${mode}`, READING_SECONDS = 75 * 60;
    const wait = { 1: 5, 2: 5, 3: 12, 4: 12 };   // giây suy nghĩ cho mỗi câu sau khi nghe xong
    const lead = { 1: 10, 2: 10, 3: 30, 4: 30 };  // giây hướng dẫn trước đoạn đầu của mỗi Part, đủ để đọc trước câu hỏi
    const firstReading = groups.findIndex(g => g.part >= 5);
    const total = groups.reduce((n, g) => n + g.questions.length, 0);
    const saved = store.get(key);
    const state = saved && saved.answers ? saved : { answers: {}, index: 0, phase: 'intro', elapsed: 0, remaining: READING_SECONDS };
    state.unsure = state.unsure || {};
    const body = root.querySelector('[data-role="body"]'), clock = root.querySelector('[data-role="clock"]');
    const palette = root.querySelector('[data-role="palette"]'), label = root.querySelector('[data-role="phase"]');
    let ticker = null, countdown = null, left = 0;

    const save = () => store.set(key, state);
    const answeredCount = () => Object.keys(state.answers).length;
    const inListening = () => state.index < (firstReading < 0 ? groups.length : firstReading);
    const partNames = { 1: 'Part 1 · Mô tả hình', 2: 'Part 2 · Hỏi – đáp', 3: 'Part 3 · Hội thoại ngắn', 4: 'Part 4 · Bài nói ngắn', 5: 'Part 5 · Hoàn thành câu', 6: 'Part 6 · Hoàn thành đoạn văn', 7: 'Part 7 · Đọc hiểu' };

    function drawPalette() {
      const free = mode === 'free' || state.phase === 'reading';
      palette.innerHTML = groups.map((g, gi) => {
        const reading = g.part >= 5;
        return g.questions.map(q => `<button type="button" class="tq-pal ${state.answers[q.n] != null ? 'is-done' : ''} ${state.unsure[q.n] ? 'is-unsure' : ''} ${gi === state.index ? 'is-current' : ''}" data-go="${gi}" ${free && (mode === 'free' || reading) ? '' : 'disabled'}>${q.n}</button>`).join('');
      }).join('');
      root.querySelector('[data-role="answered"]').textContent = `${answeredCount()}/${total}`;
    }
    function tick() {
      state.elapsed++;
      if (state.phase === 'listening' || state.phase === 'reading') { state.spent = state.spent || {}; state.spent[state.index] = (state.spent[state.index] || 0) + 1; }
      if (mode === 'exam' && state.phase === 'reading') {
        state.remaining--;
        clock.textContent = mmss(state.remaining);
        clock.classList.toggle('is-low', state.remaining <= 300);
        if (state.remaining <= 0) { submit(); return; }
      } else {
        clock.textContent = mmss(state.elapsed);
      }
      if (state.elapsed % 5 === 0) save();
    }
    function intro() {
      label.textContent = 'Hướng dẫn';
      const resume = saved && saved.phase !== 'intro';
      body.innerHTML = `<div class="tq-intro">
        <h4 class="fw-bold mb-3">${mode === 'exam' ? 'Chế độ thi thật' : 'Chế độ luyện tự do'}</h4>
        <ul class="small mb-4">${mode === 'exam'
          ? (firstReading === 0 ? '' : '<li>Phần nghe chạy liên tục, mỗi đoạn chỉ phát <b>một lần</b>, hết thời gian suy nghĩ sẽ tự sang câu kế tiếp.</li><li>Đầu mỗi Part có thời gian đọc hướng dẫn. Ở Part 3 và Part 4, trong lúc chờ trả lời, câu hỏi của đoạn sau hiện sẵn bên dưới để bạn <b>đọc trước</b>.</li><li>Part 1 và Part 2 chỉ hiện chữ cái A, B, C, D giống đề giấy.</li>') + '<li>Phần đọc có <b>75 phút</b>; hết giờ bài sẽ tự nộp. Nhịp cần giữ: Part 5 khoảng 20 giây/câu, Part 6 khoảng 8 phút, còn lại 55 phút cho Part 7.</li>'
          : '<li>Bạn tự bấm phát và có thể nghe lại, chuyển câu tùy ý.</li><li>Không giới hạn thời gian; đồng hồ chỉ đếm thời gian đã làm.</li>'}
          <li>Bấm <b>Chưa chắc</b> ở câu bạn phân vân: ô của câu đó được đánh dấu trong bảng câu hỏi, và trang kết quả lọc riêng các câu này.</li>
          <li>Bài làm được lưu trên máy này, lỡ tải lại trang vẫn tiếp tục được.</li>
          ${firstReading === 0 ? '' : '<li>Hãy đeo tai nghe và bật âm lượng trước khi bắt đầu.</li>'}</ul>
        ${sound.ok || firstReading === 0 ? '' : '<div class="alert alert-warning small">Trình duyệt này không có giọng đọc, phần nghe sẽ không phát được. Hãy dùng Chrome hoặc Edge.</div>'}
        <div class="d-flex flex-wrap gap-2">
          <button type="button" class="btn btn-primary px-4" data-act="start">${resume ? 'Tiếp tục bài đang làm' : 'Bắt đầu làm bài'}</button>
          ${resume ? '<button type="button" class="btn btn-outline-secondary" data-act="restart">Làm lại từ đầu</button>' : ''}
          ${firstReading === 0 ? '' : '<button type="button" class="btn btn-outline-secondary" data-act="voice"><i class="bi bi-volume-up me-1"></i>Thử âm thanh</button>'}
        </div></div>`;
      drawPalette();
    }
    function show() {
      clearInterval(countdown);
      const g = groups[state.index], listening = isListening(g), exam = mode === 'exam';
      state.phase = listening ? 'listening' : 'reading';
      label.textContent = partNames[g.part];
      let top = '';
      if (listening && exam) top = '<div class="tq-audio"><span class="tq-live"><i class="bi bi-broadcast me-1"></i><span data-role="audio-state">Đang phát…</span></span><button type="button" class="btn btn-outline-secondary btn-sm ms-auto" data-act="skip">Sang câu kế tiếp</button></div>';
      else if (listening) top = audioBar(true);
      const last = state.index === groups.length - 1;
      const canPrev = state.index > 0 && (!exam || (!listening && state.index > firstReading));
      const nav = exam && listening ? '' : `<div class="tq-actions">
        <button type="button" class="btn btn-outline-secondary" data-act="prev" ${canPrev ? '' : 'disabled'}><i class="bi bi-arrow-left"></i></button>
        ${last ? '<button type="button" class="btn btn-success px-4" data-act="ask-submit">Nộp bài</button>' : '<button type="button" class="btn btn-primary px-4" data-act="next">Tiếp theo <i class="bi bi-arrow-right ms-1"></i></button>'}</div>`;
      body.innerHTML = top + groupHtml(g, state, { reveal: false, imageBase, flag: true }) + nav;
      drawPalette();
      save();
      if (listening && exam) {
        const before = groups[state.index - 1];
        if (!before || before.part !== g.part) {
          setSkip('listen', 'Nghe luôn');
          count(lead[g.part], g.part >= 3 ? 'Đọc trước câu hỏi, băng chạy sau' : 'Chuẩn bị, băng chạy sau', () => listen(g));
        } else listen(g);
      }
    }
    function setSkip(act, text) {
      const btn = body.querySelector('.tq-audio button');
      if (btn) { btn.dataset.act = act; btn.textContent = text; }
    }
    function count(seconds, text, done) {
      const draw = () => { const el = body.querySelector('[data-role="audio-state"]'); if (el) el.textContent = `${text} ${left} giây`; };
      clearInterval(countdown);
      left = seconds;
      draw();
      countdown = setInterval(() => { left--; draw(); if (left <= 0) { clearInterval(countdown); done(); } }, 1000);
    }
    function listen(g) {
      clearInterval(countdown);
      setSkip('skip', 'Sang câu kế tiếp');
      body.querySelector('[data-role="audio-state"]').textContent = 'Đang phát…';
      sound.play(linesOf(g, state.index), () => {
        const after = groups[state.index + 1];
        if (after && g.part >= 3 && after.part === g.part) {       // như đề giấy: nhìn trước được câu hỏi của đoạn sau
          body.insertAdjacentHTML('beforeend', `<div class="tq-ahead"><div class="fw-semibold mb-3">Đọc trước đoạn kế tiếp</div>${groupHtml(after, state, { locked: true, imageBase })}</div>`);
        }
        count(wait[g.part] * g.questions.length, 'Trả lời trong', advance);
      });
    }
    function advance() {
      clearInterval(countdown);
      sound.stop();
      if (state.index >= groups.length - 1) { askSubmit(); return; }
      const wasListening = inListening();
      state.index++;
      if (mode === 'exam' && wasListening && !inListening()) { readingGate(); return; }
      show();
      window.scrollTo({ top: root.offsetTop - 80, behavior: 'smooth' });
    }
    function readingGate() {
      state.phase = 'gate';
      save();
      label.textContent = 'Hết phần nghe';
      body.innerHTML = `<div class="tq-intro"><h4 class="fw-bold mb-2">Hết phần Listening</h4>
        <p class="text-muted">Phần Reading gồm ${groups.filter(g => g.part >= 5).reduce((n, g) => n + g.questions.length, 0)} câu trong 75 phút. Đồng hồ chỉ chạy khi bạn bấm bắt đầu.</p>
        <button type="button" class="btn btn-primary px-4" data-act="reading">Bắt đầu phần Reading</button></div>`;
      drawPalette();
    }
    function askSubmit() {          // không dừng băng: bấm "Làm tiếp" thì phần nghe vẫn đang chạy
      const missing = total - answeredCount();
      const panel = root.querySelector('[data-role="confirm"]');
      panel.hidden = false;
      panel.querySelector('[data-role="confirm-text"]').textContent = missing ? `Bạn còn ${missing} câu chưa trả lời. Nộp bài bây giờ?` : 'Bạn đã trả lời đủ. Nộp bài?';
      panel.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
    function submit() {
      clearInterval(ticker); clearInterval(countdown); sound.stop();
      body.innerHTML = '<div class="text-center py-5 text-muted">Đang chấm bài…</div>';
      const times = {}, used = state.spent || {};
      groups.forEach((g, k) => { if (used[k]) g.questions.forEach(q => { times[q.n] = Math.round(used[k] / g.questions.length * 10) / 10; }); });
      post(root.dataset.submit, { answers: state.answers, seconds: state.elapsed, mode, times, unsure: Object.keys(state.unsure) })
        .then(d => { if (!d.ok) throw new Error(); store.del(key); location.href = d.url + '?done=1'; })
        .catch(() => { toast('Không nộp được bài, kiểm tra kết nối rồi bấm Nộp bài lại.', 'danger'); ticker = setInterval(tick, 1000); show(); });
    }
    function begin() {
      clearInterval(ticker);
      ticker = setInterval(tick, 1000);
      const enter = () => {
        root.dataset.focus = '';           // ẩn menu, hạt bay và nhân vật tới khi rời phòng thi
        if (state.phase === 'gate') readingGate(); else show();
        window.scrollTo(0, 0);
      };
      if (document.startViewTransition && !matchMedia('(prefers-reduced-motion: reduce)').matches) document.startViewTransition(enter);
      else enter();
    }
    root.addEventListener('click', e => {
      const btn = e.target.closest('button');
      if (!btn || !root.contains(btn)) return;
      if (btn.classList.contains('tq-option')) {
        const n = Number(btn.dataset.n), i = Number(btn.dataset.i);
        state.answers[n] = i;
        const box = btn.closest('.tq-options');
        box.querySelectorAll('.tq-option').forEach(o => o.classList.toggle('is-chosen', o === btn));
        drawPalette(); save();
        return;
      }
      if (btn.dataset.flag) {
        const n = btn.dataset.flag;
        if (state.unsure[n]) delete state.unsure[n]; else state.unsure[n] = true;
        btn.setAttribute('aria-pressed', !!state.unsure[n]);
        drawPalette(); save();
        return;
      }
      if (btn.dataset.go != null) { sound.stop(); state.index = Number(btn.dataset.go); show(); return; }
      const act = btn.dataset.act;
      if (act === 'start') begin();
      else if (act === 'restart') { store.del(key); location.reload(); }
      else if (act === 'voice') sound.play([{ s: 'W', text: 'This is a sound check for the listening test.' }, { s: 'M', text: 'If you can hear both voices clearly, you are ready to begin.' }]);
      else if (act === 'play') sound.play(linesOf(groups[state.index], state.index));
      else if (act === 'stop') sound.stop();
      else if (act === 'listen') listen(groups[state.index]);
      else if (act === 'skip' || act === 'next') advance();
      else if (act === 'prev') { sound.stop(); state.index--; show(); }
      else if (act === 'reading') show();
      else if (act === 'ask-submit') askSubmit();
      else if (act === 'submit') { root.querySelector('[data-role="confirm"]').hidden = true; submit(); }
      else if (act === 'cancel-submit') root.querySelector('[data-role="confirm"]').hidden = true;
    });
    root.addEventListener('change', e => { if (e.target.dataset.act === 'rate') sound.rate = Number(e.target.value); });
    cleanups.push(() => { clearInterval(ticker); clearInterval(countdown); sound.stop(); });
    clock.textContent = mode === 'exam' && state.phase === 'reading' ? mmss(state.remaining) : mmss(state.elapsed);
    intro();
  }

  // ── Bài tập ngữ pháp ───────────────────────────────────────
  function initGrammar(root) {
    const exercises = readData('toeicData');
    const body = root.querySelector('[data-role="body"]'), bar = root.querySelector('[data-role="progress"]');
    const kinds = { mcq: 'Trắc nghiệm', fill: 'Điền từ', error: 'Tìm lỗi sai', order: 'Sắp xếp câu' };
    const state = { index: 0, answers: exercises.map(() => ''), results: exercises.map(() => null), picked: [] };
    let started = Date.now();

    const grade = (ex, a) => (ex.type === 'mcq' || ex.type === 'error') ? String(a) === String(ex.answer)
      : norm(a) !== '' && ex.answers.some(x => norm(x) === norm(a));

    function render() {
      const i = state.index, ex = exercises[i], done = state.results[i] !== null, value = state.answers[i];
      bar.style.width = (state.results.filter(r => r !== null).length / exercises.length * 100) + '%';
      root.querySelector('[data-role="count"]').textContent = `Câu ${i + 1}/${exercises.length}`;
      let html = `<div class="tq-kind">${kinds[ex.type]}</div>`;
      if (ex.type === 'mcq') {
        html += `<p class="tq-stem">${rich(ex.q)}</p><div class="tq-options">` + ex.options.map((o, k) => {
          let cls = 'tq-option' + (String(value) === String(k) ? ' is-chosen' : '');
          if (done) cls += k === ex.answer ? ' is-correct' : (String(value) === String(k) ? ' is-wrong' : '');
          return `<button type="button" class="${cls}" data-pick="${k}" ${done ? 'disabled' : ''}><span class="tq-letter">${LETTERS[k]}</span><span class="tq-option-text">${esc(o)}</span></button>`;
        }).join('') + '</div>';
      } else if (ex.type === 'fill') {
        html += `<p class="tq-stem">${rich(ex.q)}</p><input type="text" class="form-control tq-input ${done ? (state.results[i] ? 'is-valid' : 'is-invalid') : ''}" data-role="text" value="${esc(value)}" placeholder="Gõ từ cần điền rồi nhấn Enter" autocomplete="off" autocapitalize="off" spellcheck="false" ${done ? 'readonly' : ''}>`;
      } else if (ex.type === 'error') {
        html += '<p class="small text-dim mb-2">Bấm vào phần có lỗi trong câu.</p><p class="tq-stem tq-parts">' + ex.parts.map((p, k) => {
          let cls = 'tq-part' + (String(value) === String(k) ? ' is-chosen' : '');
          if (done) cls += k === ex.answer ? ' is-correct' : (String(value) === String(k) ? ' is-wrong' : '');
          return `<button type="button" class="${cls}" data-pick="${k}" ${done ? 'disabled' : ''}><sup>${LETTERS[k]}</sup>${esc(p)}</button>`;
        }).join(' ') + '</p>';
      } else {
        const used = state.picked;
        html += '<p class="small text-dim mb-2">Bấm các từ theo đúng thứ tự để tạo thành câu.</p>' +
          `<div class="tq-order-line ${done ? (state.results[i] ? 'is-ok' : 'is-bad') : ''}">${used.map((w, k) => `<button type="button" class="tq-chip" data-unpick="${k}" ${done ? 'disabled' : ''}>${esc(ex.words[w])}</button>`).join('') || '<span class="text-dim small">Câu của bạn sẽ hiện ở đây</span>'}</div>` +
          `<div class="tq-order-bank">${ex.words.map((w, k) => used.includes(k) ? '' : `<button type="button" class="tq-chip" data-word="${k}" ${done ? 'disabled' : ''}>${esc(w)}</button>`).join('')}</div>`;
      }
      if (done) {
        const ok = state.results[i];
        let answer = '';
        if (ex.type === 'fill' || ex.type === 'order') answer = `<div class="mb-1">Đáp án: <strong>${esc(ex.answers[0])}</strong>${ex.answers.length > 1 ? ` <span class="text-dim">(cũng đúng: ${ex.answers.slice(1).map(esc).join(' · ')})</span>` : ''}</div>`;
        if (ex.type === 'error') answer = `<div class="mb-1">Sửa lại: <strong>${esc(ex.fix)}</strong></div>`;
        html += `<div class="tq-explain ${ok ? 'is-ok' : 'is-bad'}"><div class="fw-semibold mb-1">${ok ? '<i class="bi bi-check-circle-fill me-1"></i>Chính xác' : '<i class="bi bi-x-circle-fill me-1"></i>Chưa đúng'}</div>${answer}${rich(ex.explain)}</div>`;
      }
      const ready = ex.type === 'order' ? state.picked.length === ex.words.length : String(value) !== '';
      html += `<div class="tq-actions">
        <button type="button" class="btn btn-outline-secondary" data-act="prev" ${i ? '' : 'disabled'}><i class="bi bi-arrow-left"></i></button>
        ${done ? `<button type="button" class="btn btn-primary px-4" data-act="next">${i === exercises.length - 1 ? 'Xem kết quả' : 'Câu tiếp'} <i class="bi bi-arrow-right ms-1"></i></button>`
          : `<button type="button" class="btn btn-primary px-4" data-act="check" ${ready ? '' : 'disabled'}>Kiểm tra</button>`}</div>`;
      body.innerHTML = html;
      const input = body.querySelector('[data-role="text"]');
      if (input && !done) input.focus();
    }
    function enter(i) {
      state.index = i;
      const ex = exercises[i];
      state.picked = [];
      if (ex.type === 'order' && state.results[i] !== null && state.answers[i]) {
        // dựng lại thứ tự đã chọn từ câu đã nộp
        const pool = ex.words.map((w, k) => ({ w: norm(w), k }));
        norm(state.answers[i]).split(' ').forEach(t => { const at = pool.findIndex(p => p.w === t); if (at >= 0) state.picked.push(pool.splice(at, 1)[0].k); });
      }
      render();
    }
    function check() {
      const i = state.index, ex = exercises[i];
      if (ex.type === 'order') state.answers[i] = state.picked.map(k => ex.words[k]).join(' ');
      state.results[i] = grade(ex, state.answers[i]);
      render();
    }
    function finish() {
      body.innerHTML = '<div class="text-center py-5 text-muted">Đang lưu kết quả…</div>';
      const seconds = Math.round((Date.now() - started) / 1000);
      post(root.dataset.submit, { answers: state.answers, seconds }).then(d => {
        if (!d.ok) throw new Error();
        const pct = Math.round(d.correct / d.total * 100);
        const wrong = d.results.map((ok, k) => ok ? null : k).filter(k => k !== null);
        bar.style.width = '100%';
        body.innerHTML = `<div class="tq-result">
          <div class="tq-result-score ${pct >= 80 ? 'is-good' : pct >= 50 ? 'is-mid' : 'is-low'}">${pct}%</div>
          <h4 class="fw-bold mb-1">Đúng ${d.correct}/${d.total} câu</h4>
          <p class="text-muted mb-3">${d.completed ? 'Bài học đã được đánh dấu hoàn thành.' : ''} ${d.best != null ? `Kết quả tốt nhất: ${d.best}/${d.total}.` : ''} Thời gian: ${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')} · trung bình ${Math.round(seconds / d.total)} giây/câu.</p>
          ${wrong.length ? `<p class="small mb-2">Câu cần xem lại: ${wrong.map(k => `<button type="button" class="btn btn-sm btn-outline-danger me-1 mb-1" data-review="${k}">${k + 1}</button>`).join('')}</p>` : '<p class="small text-success">Không sai câu nào. Rất tốt!</p>'}
          <div class="d-flex flex-wrap justify-content-center gap-2 mt-3">
            ${root.dataset.lesson ? `<a class="btn btn-outline-secondary" href="${esc(root.dataset.lesson)}">Xem lại lý thuyết</a>` : `<a class="btn btn-outline-secondary" href="${esc(root.dataset.list)}">${esc(root.dataset.listLabel || 'Về danh sách bài')}</a>`}
            <button type="button" class="btn btn-outline-secondary" data-act="redo">Làm lại</button>
            ${root.dataset.next ? `<a class="btn btn-primary" href="${esc(root.dataset.next)}">${esc(root.dataset.nextLabel || 'Bài tiếp theo')} <i class="bi bi-arrow-right ms-1"></i></a>` : `<a class="btn btn-primary" href="${esc(root.dataset.list)}">Về danh sách bài</a>`}
          </div></div>`;
      }).catch(() => { toast('Không lưu được kết quả, thử lại nhé.', 'danger'); enter(exercises.length - 1); });
    }
    root.addEventListener('click', e => {
      const btn = e.target.closest('button');
      if (!btn || !root.contains(btn)) return;
      const i = state.index;
      if (btn.dataset.pick != null) { state.answers[i] = btn.dataset.pick; render(); }
      else if (btn.dataset.word != null) { state.picked.push(Number(btn.dataset.word)); render(); }
      else if (btn.dataset.unpick != null) { state.picked.splice(Number(btn.dataset.unpick), 1); render(); }
      else if (btn.dataset.review != null) enter(Number(btn.dataset.review));
      else if (btn.dataset.act === 'check') check();
      else if (btn.dataset.act === 'prev') enter(i - 1);
      else if (btn.dataset.act === 'next') { if (i === exercises.length - 1) finish(); else enter(i + 1); }
      else if (btn.dataset.act === 'redo') { started = Date.now(); state.answers = exercises.map(() => ''); state.results = exercises.map(() => null); enter(0); }
    });
    root.addEventListener('input', e => { if (e.target.dataset.role === 'text') { state.answers[state.index] = e.target.value; const b = body.querySelector('[data-act="check"]'); if (b) b.disabled = !e.target.value.trim(); } });
    root.addEventListener('keydown', e => {
      if (e.key !== 'Enter') return;
      const b = body.querySelector('[data-act="check"]:not(:disabled), [data-act="next"]');
      if (b && (e.target.dataset.role === 'text' || e.target === document.body)) { e.preventDefault(); b.click(); }
    });
    enter(0);
  }

  // ── Gửi phần đã làm khi người học rời trang giữa chừng ─────
  function saveOnLeave(root, send) {
    root.querySelector('.tq-stage-head a').addEventListener('click', send);
    window.addEventListener('pagehide', send);
    cleanups.push(() => { window.removeEventListener('pagehide', send); send(); });
  }

  // ── Thẻ từ (học từ mới) ────────────────────────────────────
  // Hàng đợi: "Chưa nhớ" đưa thẻ quay lại sau vài thẻ, "Đã nhớ" thì bỏ khỏi hàng. Học xong khi hàng đợi trống.
  const AGAIN_GAP = 3;
  function initCards(root) {
    const cards = readData('toeicData'), body = root.querySelector('[data-role="body"]'), bar = root.querySelector('[data-role="progress"]');
    if (!cards.length) return;
    const queue = cards.slice(), known = new Set(), again = new Set(), sent = new Set();
    let flipped = false, saving = false, auto = store.get('toeic-autospeak') !== false;
    const unsent = () => [...known].filter(id => !sent.has(id));
    function progress() {
      bar.style.width = (known.size / cards.length * 100) + '%';
      root.querySelector('[data-role="count"]').textContent = `Đã nhớ ${known.size}/${cards.length}`;
    }
    const actions = () => flipped
      ? `<button type="button" class="btn btn-outline-secondary" data-act="again">Chưa nhớ</button>
         <button type="button" class="btn btn-primary" data-act="known">Đã nhớ</button>`
      : '<button type="button" class="btn btn-primary" data-act="flip">Lật thẻ</button>';
    function render() {
      const c = queue[0];
      progress();
      body.innerHTML = `<div class="tq-card" data-act="flip" tabindex="0" role="button"><div class="tq-card-inner">
          <div class="tq-card-side is-front">
            <span class="tq-card-pos">${esc(c.pos)}</span>
            <div class="tq-card-word">${esc(c.w)}</div>
            <div class="tq-card-ipa">${esc(c.ipa)}</div>
            <p class="small text-dim mt-4 mb-0">${again.has(c.id) ? 'Gặp lại từ này. Bạn nhớ nghĩa chưa?' : 'Thử nhớ nghĩa rồi lật thẻ'}</p>
          </div>
          <div class="tq-card-side is-back">
            <div class="tq-card-word is-small">${esc(c.w)}</div>
            <div class="tq-card-vi">${esc(c.vi)}</div>
            <p class="tq-card-ex">${esc(c.ex)}</p><p class="tq-card-exvi">${esc(c.ex_vi)}</p>
          </div></div></div>
        <div class="tq-card-tools">
          <button type="button" class="btn btn-sm btn-outline-secondary" data-act="say" ${sound.ok ? '' : 'disabled'}><i class="bi bi-volume-up me-1"></i>Nghe từ</button>
          <button type="button" class="btn btn-sm btn-outline-secondary" data-act="say-ex" ${sound.ok && c.ex ? '' : 'disabled'}><i class="bi bi-chat-text me-1"></i>Nghe câu</button>
          <label class="small text-dim"><input type="checkbox" data-act="auto" ${auto ? 'checked' : ''}> Tự đọc</label>
        </div>
        <div class="tq-actions is-dock" data-role="actions"></div>`;
      paint();
    }
    // Chỉ đổi lớp và hai nút, không vẽ lại thẻ, để hiệu ứng lật chạy được
    function paint() {
      const card = body.querySelector('.tq-card');
      card.classList.toggle('is-flipped', flipped);
      card.querySelector('.is-front').setAttribute('aria-hidden', flipped);
      card.querySelector('.is-back').setAttribute('aria-hidden', !flipped);
      body.querySelector('[data-role="actions"]').innerHTML = actions();
    }
    const say = () => sayWord(queue[0].w, queue[0].clip);
    function flip() { flipped = !flipped; paint(); }
    function answer(ok) {
      if (!flipped || saving) return;
      const c = queue.shift();
      if (ok) known.add(c.id);
      else { again.add(c.id); queue.splice(AGAIN_GAP, 0, c); }
      flipped = false;
      if (!queue.length) { finish(); return; }
      render();
      body.querySelector('.tq-card').focus({ preventScroll: true });
      if (auto) say();
    }
    function finish() {
      sound.stop();
      saving = true;
      progress();
      body.innerHTML = '<div class="text-center py-5 text-muted">Đang lưu…</div>';
      const ids = cards.map(c => c.id);
      post(root.dataset.submit, { ids }).then(d => {
        if (!d.ok) throw new Error();
        ids.forEach(id => sent.add(id));
        const hard = cards.filter(c => again.has(c.id));
        body.innerHTML = `<div class="tq-result"><div class="tq-result-score is-good"><i class="bi bi-check2"></i></div>
          <h4 class="fw-bold mb-1">Đã nhớ ${cards.length} từ</h4>
          <p class="text-muted mb-3">${d.added ? 'Các từ mới sẽ quay lại để ôn từ ngày mai. ' : ''}Ôn ngay một lượt để nhớ lâu hơn.</p>
          ${hard.length ? `<div class="text-start mb-3"><div class="small fw-semibold mb-1">Từ phải xem lại hơn một lần:</div>${hard.map(wrongRow).join('')}</div>` : ''}
          <div class="d-flex flex-wrap justify-content-center gap-2">
            <a class="btn btn-outline-secondary" href="${esc(root.dataset.topic)}">${esc(root.dataset.topicLabel || 'Về chủ đề')}</a>
            <a class="btn btn-primary" href="${esc(root.dataset.review)}">Ôn các từ này</a></div></div>`;
      }).catch(() => {
        body.innerHTML = '<div class="text-center py-5"><p class="text-muted">Chưa lưu được kết quả. Kiểm tra mạng rồi lưu lại.</p><button type="button" class="btn btn-primary" data-act="save">Lưu lại</button></div>';
      });
    }
    root.addEventListener('click', e => {
      const t = e.target.closest('[data-act]');
      if (!t || !root.contains(t)) return;
      const act = t.dataset.act;
      if (act === 'flip') flip();
      else if (act === 'known') answer(true);
      else if (act === 'again') answer(false);
      else if (act === 'save') finish();
      else if (act === 'say') say();
      else if (act === 'say-ex') sayExample(queue[0].ex, queue[0].ex_clip);
      else if (act === 'auto') { auto = t.checked; store.set('toeic-autospeak', auto); }
    });
    const onKey = e => {
      if (!root.isConnected || e.ctrlKey || e.metaKey || e.altKey || !body.querySelector('.tq-card')) return;
      if (/^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) return;
      const press = e.key === ' ' || e.key === 'Enter';
      if (press && e.target.closest('button, a')) return;   // để nút đang được chọn tự xử lý
      if (press || e.key === 'ArrowRight') { e.preventDefault(); if (flipped) answer(true); else flip(); }
      else if (e.key === 'ArrowLeft' && flipped) { e.preventDefault(); answer(false); }
    };
    document.addEventListener('keydown', onKey);
    cleanups.push(() => document.removeEventListener('keydown', onKey));
    saveOnLeave(root, () => {
      const ids = unsent();
      if (!ids.length) return;
      ids.forEach(id => sent.add(id));
      post(root.dataset.submit, { ids }, true).catch(() => { /* đã rời trang */ });
    });
    render();
  }

  const wrongRow = w => `<div class="tq-wrong-word"><strong>${esc(w.w)}</strong> <span class="text-dim">${esc(w.ipa)}</span> — ${esc(w.vi)}</div>`;

  // ── Ôn từ vựng ─────────────────────────────────────────────
  function initQuiz(root) {
    const words = readData('toeicData'), body = root.querySelector('[data-role="body"]'), bar = root.querySelector('[data-role="progress"]');
    if (!words || !words.length) return;
    const bad = new Set(), graded = new Set(), sent = new Set(), retries = {}, steps = [];
    const canHear = w => speech.ok || !!(w.clip && sound.base());
    const others = w => words.filter((o, i) => norm(o.vi) !== norm(w.vi) && words.findIndex(x => norm(x.vi) === norm(o.vi)) === i);
    let index = -1, step = null, turn = 0, quiet = false, combo = 0, best = 0;
    const started = Date.now();
    // Mỗi từ làm một dạng tự nhớ lại, xoay vòng để không đoán trước được; `avoid` để lần hỏi lại khác dạng vừa sai
    function produce(w, avoid) {
      const kinds = ['scramble'];
      if (!quiet && canHear(w) && others(w).length >= 2) kinds.unshift('listen');
      if (w.cloze) kinds.push('cloze');
      const pool = kinds.length > 1 ? kinds.filter(k => k !== avoid) : kinds;
      return { kind: pool[turn++ % pool.length], w, retry: !!avoid };
    }
    // Nhóm tối đa 5 từ: nối nghĩa cả nhóm, rồi mỗi từ một câu tự nhớ lại
    const groups = Math.ceil(words.length / 5), per = Math.ceil(words.length / groups);
    for (let i = 0; i < words.length; i += per) {
      const batch = words.slice(i, i + per);
      if (batch.length > 1) steps.push({ kind: 'match', words: batch });
      batch.forEach(w => steps.push(produce(w)));
    }
    const isLetter = ch => /[a-z]/i.test(ch);
    const prompts = { match: 'Nối nghĩa tiếng Việt với từ tiếng Anh', listen: 'Nghe và chọn nghĩa đúng', scramble: 'Sắp xếp các chữ cái thành từ đúng', cloze: 'Điền từ còn thiếu vào chỗ trống' };
    const comboChip = root.querySelector('[data-role="combo"]');

    // Ghi kết quả một câu tự nhớ lại. Điểm của từ chỉ tính lần đầu; từ sai được hỏi lại tối đa 2 lần ở cuối lượt.
    function settle(ok, given) {
      const s = step, id = s.w.id;
      if (!ok) bad.add(id);
      graded.add(id);
      combo = ok ? combo + 1 : 0;
      best = Math.max(best, combo);
      s.again = !ok && (retries[id] || 0) < 2;
      if (s.again) { retries[id] = (retries[id] || 0) + 1; steps.push(produce(s.w, s.kind)); }
      s.result = { ok, given };
      render();
      if (s.kind !== 'listen') sayWord(s.w.w, s.w.clip);
    }

    function wordCard(w, ok, note) {
      return `<div class="tq-explain ${ok ? 'is-ok' : 'is-bad'}"><div class="fw-semibold mb-1">${ok ? '<i class="bi bi-check-circle-fill me-1"></i>Chính xác' : '<i class="bi bi-x-circle-fill me-1"></i>Chưa đúng' + (step.again ? ', sẽ hỏi lại ở cuối lượt' : '')}</div>
        ${note ? `<div class="mb-1">${note}</div>` : ''}
        <div><strong>${esc(w.w)}</strong> <span class="text-dim">${esc(w.ipa)}</span> — ${esc(w.vi)} <button type="button" class="btn btn-sm btn-link p-0 ms-1" data-act="say" ${sound.ok ? '' : 'hidden'}><i class="bi bi-volume-up"></i></button></div>
        <div class="small mt-1">${esc(w.ex)}</div><div class="small text-dim">${esc(w.ex_vi)}</div></div>`;
    }
    const nextButton = () => `<div class="tq-actions is-dock"><button type="button" class="btn btn-primary" data-act="next">${index + 1 < steps.length ? 'Tiếp theo' : 'Xem tổng kết'}</button></div>`;

    function renderMatch() {
      const s = step, all = s.done.size === s.words.length;
      const item = (w, side) => {
        let cls = 'tq-option tq-match-item';
        if (s.done.has(w.id)) cls += ' is-correct';
        else if (s.flash && s.flash[side] === w.id) cls += ' is-wrong';
        else if (s.pick[side] === w.id) cls += ' is-chosen';
        return `<button type="button" class="${cls}" data-side="${side}" data-id="${esc(w.id)}" ${s.done.has(w.id) || s.flash ? 'disabled' : ''}>${side === 'vi' ? esc(w.vi) : `<strong>${esc(w.w)}</strong>`}</button>`;
      };
      return `<p class="small text-dim mb-3">Bấm một nghĩa ở cột trái rồi bấm từ tương ứng ở cột phải.</p>
        <div class="tq-match"><div class="tq-match-col">${s.words.map(w => item(w, 'vi')).join('')}</div><div class="tq-match-col">${s.right.map(w => item(w, 'en')).join('')}</div></div>
        ${all ? `<div class="tq-explain is-ok"><i class="bi bi-check-circle-fill me-1"></i>Đã nối xong ${s.words.length} cặp${s.errors ? ` · nối nhầm ${s.errors} lần` : ', không nhầm lần nào'}.</div>${nextButton()}` : ''}`;
    }
    function renderListen() {
      const s = step, r = s.result;
      return `<div class="text-center mb-4"><button type="button" class="btn btn-primary rounded-circle tq-listen-btn" data-act="say" aria-label="Nghe lại"><i class="bi bi-volume-up-fill"></i></button>
          <div class="small text-dim mt-2">Bấm để nghe lại</div></div>
        <div class="tq-options">${s.choices.map((c, i) => {
          const cls = !r ? '' : c.id === s.w.id ? 'is-correct' : c.id === r.given ? 'is-wrong' : '';
          return `<button type="button" class="tq-option ${cls}" data-choice="${esc(c.id)}" ${r ? 'disabled' : ''}><span class="tq-letter">${i + 1}</span><span>${esc(c.vi)}</span></button>`;
        }).join('')}</div>
        ${r ? wordCard(s.w, r.ok) + nextButton() : '<div class="tq-actions justify-content-center"><button type="button" class="btn btn-link btn-sm" data-act="quiet">Không tiện nghe lúc này</button></div>'}`;
    }
    function renderScramble() {
      const s = step, w = s.w;
      let slot = 0;
      const slots = s.pattern.map(ch => {
        if (!isLetter(ch)) return `<span class="tq-slot is-fixed">${ch === ' ' ? '&nbsp;' : esc(ch)}</span>`;
        const tile = s.placed[slot], at = slot++;
        return `<button type="button" class="tq-slot ${tile != null ? 'is-filled' : ''} ${s.result ? (s.result.ok ? 'is-ok' : 'is-bad') : ''}" data-slot="${at}" ${s.result || tile == null ? 'disabled' : ''}>${tile != null ? esc(s.tiles[tile]) : ''}</button>`;
      }).join('');
      const tiles = s.tiles.map((ch, i) => `<button type="button" class="tq-tile" data-tile="${i}" ${s.result || s.placed.includes(i) ? 'disabled' : ''}>${esc(ch)}</button>`).join('');
      return `<div class="tq-quiz-word is-vi">${esc(w.vi)}</div><p class="small text-dim mb-3">(${esc(w.pos)}) · bấm các chữ cái theo đúng thứ tự, hoặc gõ bằng bàn phím</p>
        <div class="tq-slots">${slots}</div><div class="tq-tiles">${tiles}</div>
        ${s.result ? wordCard(w, s.result.ok) + nextButton() : '<div class="tq-actions is-dock"><button type="button" class="btn btn-outline-secondary" data-act="giveup">Không nhớ</button><button type="button" class="btn btn-outline-secondary" data-act="clear">Xoá hết</button></div>'}`;
    }
    function renderCloze() {
      const s = step, w = s.w, c = w.cloze, r = s.result;
      const input = `<input type="text" class="tq-cloze-input ${r ? (r.ok ? 'is-ok' : 'is-bad') : ''}" data-role="text" value="${r ? esc(r.given) : esc(s.draft || '')}" size="${Math.max(c.answer.length + 2, 8)}" autocomplete="off" autocapitalize="off" spellcheck="false" ${r ? 'readonly' : ''}>`;
      return `<div class="tq-cloze">${esc(c.before)}${input}${esc(c.after)}</div>
        <p class="small text-dim mb-0">Gợi ý nghĩa: <strong>${esc(w.vi)}</strong> (${esc(w.pos)})</p>
        ${s.hint ? '<p class="small text-warning mt-2 mb-0"><i class="bi bi-lightbulb me-1"></i>Đúng từ rồi, nhưng cần đổi dạng của từ cho hợp với câu. Thử lại nhé.</p>' : ''}
        ${r ? wordCard(w, r.ok, r.ok ? '' : `Đáp án: <strong>${esc(c.answer)}</strong>`) + nextButton() : '<div class="tq-actions is-dock"><button type="button" class="btn btn-outline-secondary" data-act="giveup">Không nhớ</button><button type="button" class="btn btn-primary" data-act="check">Kiểm tra</button></div>'}`;
    }
    function render() {
      bar.style.width = (index / steps.length * 100) + '%';
      root.querySelector('[data-role="count"]').textContent = `Câu ${index + 1}/${steps.length}`;
      comboChip.hidden = combo < 2;
      comboChip.textContent = `${combo} câu đúng liền`;
      comboChip.classList.toggle('is-peak', combo > 0 && combo % 5 === 0);
      const html = step.kind === 'match' ? renderMatch() : step.kind === 'listen' ? renderListen() : step.kind === 'scramble' ? renderScramble() : renderCloze();
      body.innerHTML = `<div class="tq-kind">${step.retry ? 'Hỏi lại từ sai: ' + prompts[step.kind].toLowerCase() : prompts[step.kind]}</div>${html}`;
      const input = body.querySelector('[data-role="text"]'), next = body.querySelector('[data-act="next"]');
      if (next) next.focus();
      else if (input) { input.focus(); input.setSelectionRange(input.value.length, input.value.length); }
    }
    function advance() {
      index++;
      step = steps[index];
      if (!step) { finish(); return; }
      if (step.kind === 'match') Object.assign(step, { right: shuffle(step.words), pick: {}, done: new Set(), errors: 0, flash: null });
      else if (step.kind === 'listen') Object.assign(step, { result: null, choices: shuffle([step.w, ...shuffle(others(step.w)).slice(0, 3)]) });
      else if (step.kind === 'scramble') {
        const pattern = step.w.w.split(''), letters = pattern.filter(isLetter);
        let tiles = shuffle(letters);
        for (let i = 0; i < 5 && letters.length > 1 && tiles.join('') === letters.join(''); i++) tiles = shuffle(letters);
        Object.assign(step, { pattern, letters, tiles, placed: new Array(letters.length).fill(null), result: null });
      } else Object.assign(step, { result: null, hint: false, draft: '' });
      render();
      if (step.kind === 'listen') sayWord(step.w.w, step.w.clip);
    }

    function pickMatch(side, id) {
      const s = step;
      if (s.flash) return;
      s.pick[side] = s.pick[side] === id ? null : id;
      if (s.pick.vi && s.pick.en) {
        if (s.pick.vi === s.pick.en) { s.done.add(s.pick.vi); s.pick = {}; }
        else {
          bad.add(s.pick.vi); bad.add(s.pick.en);
          s.errors++;
          combo = 0;
          s.flash = { vi: s.pick.vi, en: s.pick.en };
          s.pick = {};
          setTimeout(() => { if (step === s) { s.flash = null; render(); } }, 650);
        }
      }
      render();
    }
    function finishScramble(ok) {
      const s = step;
      if (!ok) { s.placed = s.letters.map((ch, i) => i); s.tiles = s.letters.slice(); }
      settle(ok);
    }
    function placeTile(i) {
      const s = step, at = s.placed.indexOf(null);
      if (s.result || at < 0 || s.placed.includes(i)) return;
      s.placed[at] = i;
      if (s.placed.includes(null)) { render(); return; }
      finishScramble(s.placed.map(t => s.tiles[t]).join('').toLowerCase() === s.letters.join('').toLowerCase());
    }
    function typeLetter(key) {
      const s = step;
      if (key === 'Backspace') {
        let last = -1;
        s.placed.forEach((t, i) => { if (t != null) last = i; });
        if (last >= 0) { s.placed[last] = null; render(); }
        return;
      }
      const i = s.tiles.findIndex((ch, t) => ch.toLowerCase() === key.toLowerCase() && !s.placed.includes(t));
      if (i >= 0) placeTile(i);
    }
    function checkCloze(given, gaveUp) {
      const s = step, target = norm(s.w.cloze.answer), typed = norm(given);
      if (s.result || (!gaveUp && !typed)) return;
      const ok = typed === target;
      if (!ok && !gaveUp && !s.hint && typed === norm(s.w.w)) { s.hint = true; s.draft = given; render(); return; }
      settle(ok, given);
    }

    const pending = () => words.filter(w => graded.has(w.id) && !sent.has(w.id)).map(w => ({ id: w.id, ok: !bad.has(w.id) }));
    function finish() {
      sound.stop();
      body.innerHTML = '<div class="text-center py-5 text-muted">Đang lưu kết quả…</div>';
      const results = pending();
      (results.length ? post(root.dataset.submit, { results }) : Promise.resolve({ ok: true })).then(d => {
        if (!d.ok) throw new Error();
        results.forEach(r => sent.add(r.id));
        summary(d.xp_gained || 0);
      }).catch(() => {
        body.innerHTML = '<div class="text-center py-5"><p class="text-muted">Chưa lưu được kết quả. Kiểm tra mạng rồi lưu lại.</p><button type="button" class="btn btn-primary" data-act="save">Lưu lại</button></div>';
      });
    }
    function summary(xp) {
      const wrong = words.filter(w => bad.has(w.id)), right = words.length - wrong.length, pct = Math.round(right / words.length * 100);
      bar.style.width = '100%';
      comboChip.hidden = true;
      root.querySelector('[data-role="count"]').textContent = '';
      body.innerHTML = `<div class="tq-result">
          <div class="tq-result-score ${pct >= 80 ? 'is-good' : pct >= 50 ? 'is-mid' : 'is-low'}">${pct}%</div>
          <h4 class="fw-bold mb-1">Nhớ ${right}/${words.length} từ ngay lần đầu</h4>
          <p class="text-muted mb-3">${right ? 'Từ đã nhớ sẽ lâu hơn mới hỏi lại.' : 'Các từ này sẽ sớm quay lại để bạn ôn thêm.'}</p>
          <dl class="tq-tally"><div><dt>Đúng liền dài nhất</dt><dd>${best} câu</dd></div><div><dt>Thời gian</dt><dd>${mmss((Date.now() - started) / 1000)}</dd></div>${xp ? `<div class="is-xp"><dt>Thưởng ôn từ hôm nay</dt><dd>+${xp} XP</dd></div>` : ''}</dl>
          ${wrong.length ? `<div class="text-start mb-3"><div class="small fw-semibold mb-1">Đã đưa vào mục Dễ quên:</div>${wrong.map(wrongRow).join('')}</div>` : ''}
          <div class="d-flex flex-wrap justify-content-center gap-2">
            <a class="btn btn-outline-secondary" href="${esc(root.dataset.home)}">${esc(root.dataset.homeLabel || 'Về trang từ vựng')}</a>
            ${root.dataset.setup ? `<a class="btn btn-outline-secondary" href="${esc(root.dataset.setup)}">Chọn phần khác</a>` : ''}
            ${wrong.length ? `<a class="btn btn-outline-danger" href="${esc(root.dataset.hard)}">Ôn từ dễ quên</a>` : ''}
            <a class="btn btn-primary" href="${esc(location.href)}">Ôn lượt nữa</a></div></div>`;
      if (pct >= 80 && window.LifeFX) window.LifeFX.confetti();
    }

    root.addEventListener('click', e => {
      const btn = e.target.closest('button');
      if (!btn || !root.contains(btn)) return;
      const act = btn.dataset.act;
      if (act === 'save') { finish(); return; }
      if (!step) return;
      if (act === 'next') advance();
      else if (act === 'say') sayWord(step.w.w, step.w.clip);
      else if (act === 'quiet') {
        quiet = true;
        for (let i = index; i < steps.length; i++) if (steps[i].kind === 'listen') steps[i] = { ...produce(steps[i].w), retry: steps[i].retry };
        sound.stop();
        index--;
        advance();
      }
      else if (btn.dataset.choice) settle(btn.dataset.choice === step.w.id, btn.dataset.choice);
      else if (btn.dataset.side) pickMatch(btn.dataset.side, btn.dataset.id);
      else if (btn.dataset.tile != null) placeTile(Number(btn.dataset.tile));
      else if (btn.dataset.slot != null) { step.placed[Number(btn.dataset.slot)] = null; render(); }
      else if (act === 'clear') { step.placed.fill(null); render(); }
      else if (act === 'giveup') { if (step.kind === 'scramble') finishScramble(false); else checkCloze(body.querySelector('[data-role="text"]').value, true); }
      else if (act === 'check') checkCloze(body.querySelector('[data-role="text"]').value, false);
    });
    const onKey = e => {
      if (!step || !root.isConnected || e.ctrlKey || e.metaKey || e.altKey) return;
      if (step.kind === 'cloze' && e.key === 'Enter' && e.target.dataset && e.target.dataset.role === 'text' && !step.result) { e.preventDefault(); checkCloze(e.target.value, false); }
      else if (step.kind === 'listen' && !step.result && /^[1-4]$/.test(e.key)) { const c = step.choices[e.key - 1]; if (c) { e.preventDefault(); settle(c.id === step.w.id, c.id); } }
      else if (step.kind === 'scramble' && !step.result && !/^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) && (e.key === 'Backspace' || /^[a-z]$/i.test(e.key))) { e.preventDefault(); typeLetter(e.key); }
    };
    document.addEventListener('keydown', onKey);
    cleanups.push(() => document.removeEventListener('keydown', onKey));
    saveOnLeave(root, () => {
      const results = pending();
      if (!results.length) return;
      results.forEach(r => sent.add(r.id));
      post(root.dataset.submit, { results }, true).catch(() => { /* đã rời trang */ });
    });
    advance();
  }

  // ── Chép chính tả ──────────────────────────────────────────
  function diffWords(target, typed) {
    const a = norm(target).split(' ').filter(Boolean), b = norm(typed).split(' ').filter(Boolean);
    const dp = Array.from({ length: a.length + 1 }, () => new Array(b.length + 1).fill(0));
    for (let i = a.length - 1; i >= 0; i--) for (let j = b.length - 1; j >= 0; j--) dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
    const hit = new Array(a.length).fill(false);
    let i = 0, j = 0;
    while (i < a.length && j < b.length) { if (a[i] === b[j]) { hit[i] = true; i++; j++; } else if (dp[i + 1][j] >= dp[i][j + 1]) i++; else j++; }
    return { hit, correct: hit.filter(Boolean).length, total: a.length, extra: b.length > a.length };
  }
  function initDictation(root) {
    const items = readData('toeicData'), body = root.querySelector('[data-role="body"]'), bar = root.querySelector('[data-role="progress"]');
    const state = { index: 0, typed: items.map(() => ''), checked: items.map(() => false) }, started = Date.now();
    function play(rate) { const item = items[state.index]; sound.play([{ s: item.s || (state.index % 2 ? 'M' : 'W'), text: item.text, src: item.src || '', gap: 0 }], null, { rate }); }
    function render() {
      const i = state.index, item = items[i], done = state.checked[i];
      bar.style.width = (state.checked.filter(Boolean).length / items.length * 100) + '%';
      root.querySelector('[data-role="count"]').textContent = `Câu ${i + 1}/${items.length}`;
      let html = `<div class="tq-audio">${sound.ok ? '<button type="button" class="btn btn-primary btn-sm" data-act="play"><i class="bi bi-play-fill me-1"></i>Nghe</button><button type="button" class="btn btn-outline-secondary btn-sm" data-act="slow"><i class="bi bi-hourglass-split me-1"></i>Nghe chậm</button>' : '<span class="small text-warning">Trình duyệt này không có giọng đọc. Hãy dùng Chrome hoặc Edge.</span>'}<span class="small text-dim ms-auto">Nghe bao nhiêu lần cũng được</span></div>
        <textarea class="form-control tq-input" rows="2" data-role="text" placeholder="Gõ lại câu bạn nghe được rồi nhấn Enter" autocomplete="off" autocapitalize="off" spellcheck="false" ${done ? 'readonly' : ''}>${esc(state.typed[i])}</textarea>`;
      if (done) {
        const d = diffWords(item.text, state.typed[i]), words = item.text.split(/\s+/);
        const ok = d.correct === d.total && !d.extra;
        html += `<div class="tq-explain ${ok ? 'is-ok' : 'is-bad'}"><div class="fw-semibold mb-1">${ok ? '<i class="bi bi-check-circle-fill me-1"></i>Chính xác' : `Đúng ${d.correct}/${d.total} từ`}</div>
          <div class="tq-diff">${words.map((w, k) => `<span class="${d.hit[k] ? 'is-hit' : 'is-miss'}">${esc(w)}</span>`).join(' ')}</div>
          ${item.vi ? `<div class="small text-dim mt-1">${esc(item.vi)}</div>` : ''}</div>`;
      }
      html += `<div class="tq-actions"><button type="button" class="btn btn-outline-secondary" data-act="prev" ${i ? '' : 'disabled'}><i class="bi bi-arrow-left"></i></button>
        ${done ? `<button type="button" class="btn btn-primary px-4" data-act="next">${i === items.length - 1 ? 'Xem kết quả' : 'Câu tiếp'} <i class="bi bi-arrow-right ms-1"></i></button>`
          : '<button type="button" class="btn btn-primary px-4" data-act="check">Kiểm tra</button>'}</div>`;
      body.innerHTML = html;
      const input = body.querySelector('[data-role="text"]');
      if (input && !done) input.focus();
    }
    function go(i) { sound.stop(); state.index = i; render(); if (!state.checked[i]) play(1); }
    function finish() {
      sound.stop();
      body.innerHTML = '<div class="text-center py-5 text-muted">Đang lưu kết quả…</div>';
      post(root.dataset.submit, { typed: state.typed, seconds: Math.round((Date.now() - started) / 1000) })
        .then(d => { if (d.ok) location.href = d.url; else throw new Error(); })
        .catch(() => { toast('Không lưu được kết quả, thử lại nhé.', 'danger'); render(); });
    }
    root.addEventListener('click', e => {
      const btn = e.target.closest('button');
      if (!btn || !root.contains(btn)) return;
      const act = btn.dataset.act;
      if (act === 'play') play(1);
      else if (act === 'slow') play(0.7);
      else if (act === 'check') { state.checked[state.index] = true; render(); }
      else if (act === 'prev') go(state.index - 1);
      else if (act === 'next') { if (state.index === items.length - 1) finish(); else go(state.index + 1); }
      else if (act === 'begin') go(0);
    });
    root.addEventListener('input', e => { if (e.target.dataset.role === 'text') state.typed[state.index] = e.target.value; });
    cleanups.push(() => sound.stop());
    root.addEventListener('keydown', e => {
      if (e.key === 'Enter' && !e.shiftKey && e.target.dataset.role === 'text') {
        e.preventDefault();
        const b = body.querySelector('[data-act="check"], [data-act="next"]');
        if (b) b.click();
      }
    });
    body.innerHTML = `<div class="tq-intro text-center"><p class="text-muted">Nghe từng câu, gõ lại, rồi so với đáp án từng từ một. Nghe bao nhiêu lần cũng được.</p><button type="button" class="btn btn-primary px-4" data-act="begin"><i class="bi bi-play-fill me-1"></i>Bắt đầu</button></div>`;
  }

  // ── Luyện phát âm (nhận diện giọng nói của trình duyệt) ─────
  function editDistance(a, b) {
    let prev = Array.from({ length: b.length + 1 }, (_, j) => j);
    for (let i = 1; i <= a.length; i++) {
      const row = [i];
      for (let j = 1; j <= b.length; j++) row[j] = Math.min(prev[j] + 1, row[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
      prev = row;
    }
    return prev[b.length];
  }
  // So điều máy nghe được (nhiều phương án) với mẫu, lấy phương án khớp nhất. Trả về {score 0-100, heard, hit}
  function speakScore(target, heard, sentence) {
    const goal = norm(target);
    let best = null;
    heard.forEach(text => {
      const said = norm(text);
      let score, hit = null;
      if (sentence) {
        const d = diffWords(target, text);
        hit = d.hit;
        score = d.total ? Math.round(d.correct / d.total * 100) : 0;
      } else if (said === goal || (' ' + said + ' ').includes(' ' + goal + ' ')) score = 100;
      else score = Math.max(0, Math.round((1 - editDistance(goal, said) / Math.max(goal.length, said.length, 1)) * 100));
      if (!best || score > best.score) best = { score, heard: text, hit };
    });
    return best || { score: 0, heard: '', hit: null };
  }
  function initSpeak(root) {
    const all = readData('toeicData') || [], body = root.querySelector('[data-role="body"]'), bar = root.querySelector('[data-role="progress"]');
    const sentence = root.dataset.mode === 'sentence', pass = Number(root.dataset.pass) || 80;
    const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    const ERRORS = {
      'not-allowed': 'Trình duyệt chưa được phép dùng micro. Bấm biểu tượng ổ khoá cạnh thanh địa chỉ để cho phép rồi thử lại.',
      'service-not-allowed': 'Trình duyệt chặn nhận diện giọng nói trên trang này.',
      'audio-capture': 'Không tìm thấy micro. Kiểm tra micro đã cắm và đang bật.',
      'no-speech': 'Chưa nghe thấy gì. Bấm nút micro rồi nói to, rõ hơn một chút.',
      'network': 'Nhận diện giọng nói cần kết nối mạng. Kiểm tra mạng rồi thử lại.',
    };
    let items = all, state, recognizer = null;
    const started = Date.now();
    const text = item => sentence ? item.ex : item.w;
    const tone = score => score >= pass ? 'is-good' : score >= 50 ? 'is-mid' : 'is-low';
    function reset(list) { items = list; state = { index: 0, listening: false, error: '', results: {} }; }
    function stopListening() { if (recognizer) { try { recognizer.abort(); } catch (e) { /* đã dừng */ } recognizer = null; } state.listening = false; }
    function model() { stopListening(); render(); speech.speak([{ s: 'W', text: text(items[state.index]) }]); }
    function listen() {
      if (!Recognition) return;
      if (state.listening) { stopListening(); render(); return; }
      speech.stop();
      const item = items[state.index], rec = new Recognition();
      rec.lang = 'en-US'; rec.interimResults = false; rec.continuous = false; rec.maxAlternatives = 5;
      rec.onresult = e => {
        const heard = [...e.results[0]].map(a => a.transcript).filter(Boolean);
        const now = speakScore(text(item), heard, sentence), old = state.results[item.id];
        state.results[item.id] = { ...now, best: Math.max(now.score, old ? old.best : 0), tries: (old ? old.tries : 0) + 1 };
        state.error = '';
      };
      rec.onerror = e => { if (e.error !== 'aborted') state.error = ERRORS[e.error] || 'Không nhận diện được, thử lại nhé.'; };
      rec.onend = () => { if (recognizer === rec) { recognizer = null; state.listening = false; render(); } };
      recognizer = rec; state.listening = true; state.error = '';
      try { rec.start(); } catch (e) { recognizer = null; state.listening = false; state.error = 'Không bật được micro, thử lại nhé.'; }
      render();
    }
    function feedback(item) {
      const r = state.results[item.id];
      if (state.error) return `<div class="tq-explain is-bad"><i class="bi bi-exclamation-circle me-1"></i>${esc(state.error)}</div>`;
      if (!r) return '';
      const words = sentence && r.hit ? `<div class="tq-diff mt-1">${item.ex.split(/\s+/).map((w, k) => `<span class="${r.hit[k] ? 'is-hit' : 'is-miss'}">${esc(w)}</span>`).join(' ')}</div>` : '';
      const verdict = r.score >= pass ? '<i class="bi bi-check-circle-fill me-1"></i>Rõ ràng' : r.score >= 50 ? 'Gần đúng, thử lại lần nữa' : 'Máy chưa nghe ra, nghe mẫu rồi nói lại';
      return `<div class="tq-explain ${r.score >= pass ? 'is-ok' : 'is-bad'}" aria-live="polite">
          <div class="d-flex justify-content-between align-items-center gap-2"><span class="fw-semibold">${verdict}</span><span class="tq-speak-score ${tone(r.score)}">${r.score}</span></div>
          <div class="small mt-1">Máy nghe được: <strong>${esc(r.heard) || '(không rõ)'}</strong></div>${words}
          ${r.tries > 1 ? `<div class="small text-dim mt-1">Điểm cao nhất sau ${r.tries} lần: ${r.best}</div>` : ''}</div>`;
    }
    function render() {
      const item = items[state.index], last = state.index === items.length - 1;
      bar.style.width = (Object.keys(state.results).length / items.length * 100) + '%';
      root.querySelector('[data-role="count"]').textContent = `${state.index + 1}/${items.length}`;
      const notice = Recognition ? '' : '<div class="alert alert-warning small py-2"><i class="bi bi-mic-mute me-1"></i>Trình duyệt này chưa hỗ trợ nhận diện giọng nói. Hãy mở bằng Chrome hoặc Edge để được chấm điểm; ở đây bạn vẫn nghe mẫu và nói theo được.</div>';
      body.innerHTML = `${notice}<div class="tq-card tq-speak-card"><div class="tq-card-face">
            <span class="tq-card-pos">${esc(item.pos)}</span>
            ${sentence ? `<div class="tq-speak-sentence">${esc(item.ex)}</div><p class="tq-card-exvi">${esc(item.ex_vi)}</p><p class="small text-dim mb-0">${esc(item.w)}: ${esc(item.vi)}</p>`
              : `<div class="tq-card-word">${esc(item.w)}</div><div class="tq-card-ipa">${esc(item.ipa)}</div><div class="tq-card-vi mt-2">${esc(item.vi)}</div>`}
          </div></div>
        ${feedback(item)}
        <div class="tq-actions">
          <button type="button" class="btn btn-outline-secondary" data-act="prev" ${state.index ? '' : 'disabled'} aria-label="Mục trước"><i class="bi bi-arrow-left"></i></button>
          <button type="button" class="btn btn-outline-secondary" data-act="model" ${speech.ok ? '' : 'disabled'}><i class="bi bi-volume-up me-1"></i>Nghe mẫu</button>
          <button type="button" class="btn ${state.listening ? 'btn-danger tq-mic-live' : 'btn-primary'} px-3" data-act="listen" ${Recognition ? '' : 'disabled'} aria-pressed="${state.listening}"><i class="bi ${state.listening ? 'bi-stop-fill' : 'bi-mic-fill'} me-1"></i>${state.listening ? 'Đang nghe…' : 'Nói'}</button>
          <button type="button" class="btn btn-outline-primary" data-act="next">${last ? 'Kết thúc' : 'Tiếp'} <i class="bi bi-arrow-right ms-1"></i></button>
        </div>`;
    }
    function go(i) { stopListening(); speech.stop(); state.index = i; state.error = ''; render(); }
    function summary(saved) {
      const done = items.filter(i => state.results[i.id]), weak = done.filter(i => state.results[i.id].best < pass);
      const average = done.length ? Math.round(done.reduce((sum, i) => sum + state.results[i.id].best, 0) / done.length) : 0;
      root.querySelector('[data-role="count"]').textContent = '';
      bar.style.width = '100%';
      const back = `<a class="btn btn-outline-secondary" href="${esc(root.dataset.back)}">Quay lại</a>`;
      if (!done.length) {
        body.innerHTML = `<div class="tq-result"><h4 class="fw-bold mb-1">Chưa có lượt nói nào</h4><p class="text-muted mb-3">Bấm nút Nói ở mỗi mục để được chấm điểm.</p>
          <div class="d-flex flex-wrap justify-content-center gap-2">${back}<button type="button" class="btn btn-primary" data-act="again">Luyện lại</button></div></div>`;
        return;
      }
      body.innerHTML = `<div class="tq-result"><div class="tq-result-score ${tone(average)}">${average}</div>
          <h4 class="fw-bold mb-1">Đạt ${done.length - weak.length}/${done.length} mục</h4>
          <p class="text-muted mb-3">Điểm trung bình ${average}/100, mức đạt là ${pass}.${saved ? '' : ' Kết quả chưa lưu được vào lịch sử.'}</p>
          ${weak.length ? `<div class="text-start mb-3"><div class="small fw-semibold mb-1">Nên luyện lại</div>${weak.map(i => `<div class="tq-speak-row"><span class="min-w-0 text-truncate">${esc(text(i))}</span><span class="tq-speak-score ${tone(state.results[i.id].best)}">${state.results[i.id].best}</span></div>`).join('')}</div>` : ''}
          <div class="d-flex flex-wrap justify-content-center gap-2">${back}
            ${weak.length ? '<button type="button" class="btn btn-primary" data-act="weak"><i class="bi bi-arrow-repeat me-1"></i>Luyện lại mục chưa đạt</button>' : '<button type="button" class="btn btn-primary" data-act="again">Luyện lại từ đầu</button>'}</div></div>`;
      state.weak = weak;
    }
    function finish() {
      stopListening(); speech.stop();
      const results = items.filter(i => state.results[i.id]).map(i => ({ id: i.id, score: state.results[i.id].best }));
      if (!results.length) { summary(true); return; }
      body.innerHTML = '<div class="text-center py-5 text-muted">Đang lưu kết quả…</div>';
      post(root.dataset.submit, { mode: root.dataset.mode, results, seconds: Math.round((Date.now() - started) / 1000) })
        .then(d => summary(!!d.ok)).catch(() => summary(false));
    }
    root.addEventListener('click', e => {
      const t = e.target.closest('[data-act]');
      if (!t || !root.contains(t)) return;
      const act = t.dataset.act;
      if (act === 'model') model();
      else if (act === 'listen') listen();
      else if (act === 'prev') go(state.index - 1);
      else if (act === 'next') { if (state.index === items.length - 1) finish(); else go(state.index + 1); }
      else if (act === 'again') { reset(all); render(); }
      else if (act === 'weak') { reset(state.weak); render(); }
    });
    cleanups.push(() => { stopListening(); speech.stop(); });
    if (!all.length) { body.innerHTML = '<p class="text-muted text-center py-4">Bài này chưa có mục nào để luyện ở chế độ này.</p>'; return; }
    reset(all);
    render();
  }

  // ── Nút lẻ: gắn sao, nghe từ ───────────────────────────────
  function initMisc() {
    const onClick = e => {
      const lineOf = n => ({ s: n.dataset.voice || 'W', text: n.dataset.say, src: n.dataset.clip || '', gap: Number(n.dataset.gap) || 0 });
      const run = e.target.closest('[data-act="play-lines"], [data-act="shadow-lines"], [data-act="stop-lines"]');
      if (run) {
        e.preventDefault();
        if (run.dataset.act === 'stop-lines') { sound.stop(); return; }
        const shadow = run.dataset.act === 'shadow-lines';
        const lines = [...run.closest('[data-lines]').querySelectorAll('[data-say]')].map(lineOf).filter(l => !shadow || !isLetterClip(l));
        sound.play(lines, null, { shadow });
        return;
      }
      const say = e.target.closest('[data-say]');
      if (say) { e.preventDefault(); sound.play([lineOf(say)]); return; }
      const star = e.target.closest('[data-star-word]');
      if (star) {
        e.preventDefault();
        post(star.dataset.url, { id: star.dataset.starWord }).then(d => {
          if (!d.ok) { toast(d.error || 'Không gắn sao được.', 'warning'); return; }
          star.classList.toggle('is-on', d.starred);
          star.querySelector('i').className = d.starred ? 'bi bi-star-fill' : 'bi bi-star';
        }).catch(() => toast('Không lưu được, thử lại nhé.', 'danger'));
      }
    };
    // Tick "đã học" bên cạnh từng từ, và chọn chủ đề ở trang ôn tập
    const setRow = (box, learned, d) => {
      const row = box.closest('[data-word-row]');
      if (!row) return;
      row.querySelector('[data-role="badge"]').innerHTML = learned ? '<span class="badge text-bg-primary">Đã học</span>' : '<span class="badge text-bg-secondary">Chưa học</span>';
      row.querySelector('[data-role="learned-only"]').hidden = !learned;
      if (!learned) {
        row.classList.remove('is-hard');
        row.querySelector('[data-role="right"]').textContent = '0';
        row.querySelector('[data-role="wrong"]').textContent = '0';
        const star = row.querySelector('[data-star-word]');
        star.classList.remove('is-on');
        star.querySelector('i').className = 'bi bi-star';
      }
      const count = document.querySelector('[data-role="learned-count"]'), fill = document.querySelector('[data-role="learned-bar"]');
      if (count && d.topic_learned != null) {
        count.textContent = d.topic_learned;
        if (fill) fill.style.width = Math.min(100, d.topic_learned / Number(count.dataset.total || 1) * 100) + '%';
      }
    };
    const countPicked = form => {
      const out = form.querySelector('[data-role="picked"]');
      if (out) out.textContent = form.querySelectorAll('input[name="topic"]:checked').length;
      form.querySelectorAll('[data-check-all]').forEach(all => {
        const group = [...form.querySelectorAll(`[data-check-group="${all.dataset.checkAll}"]`)], on = group.filter(c => c.checked).length;
        all.checked = on === group.length && on > 0;
        all.indeterminate = on > 0 && on < group.length;
      });
    };
    const onChange = e => {
      const box = e.target;
      if (box.dataset && box.dataset.learnWord) {
        const learned = box.checked;
        box.disabled = true;
        post(box.dataset.url, { id: box.dataset.learnWord, learned }).then(d => {
          if (!d.ok) throw new Error();
          setRow(box, learned, d);
        }).catch(() => { box.checked = !learned; toast('Không lưu được, thử lại nhé.', 'danger'); }).finally(() => { box.disabled = false; });
        return;
      }
      const form = box.closest && box.closest('[data-review-setup]');
      if (!form) return;
      if (box.dataset.checkAll) form.querySelectorAll(`[data-check-group="${box.dataset.checkAll}"]`).forEach(c => { c.checked = box.checked; });
      countPicked(form);
    };
    document.addEventListener('click', onClick);
    document.addEventListener('change', onChange);
    document.querySelectorAll('[data-review-setup]').forEach(countPicked);
    // Vừa nộp đề: trời sáng dần rồi điểm mới đếm lên. Chỉ một lần, tải lại trang thì không diễn lại.
    const dawn = document.querySelector('.tq-dawn');
    if (dawn) {
      history.replaceState(history.state, '', location.pathname);
      if (matchMedia('(prefers-reduced-motion: reduce)').matches) dawn.remove();
      else {
        document.body.append(dawn);
        dawn.addEventListener('animationend', e => { if (e.target === dawn) dawn.remove(); });
        const score = document.querySelector('.tq-result-score');
        const timer = setTimeout(() => { if (score && window.LifeFX) window.LifeFX.countUp(score); }, 900);
        cleanups.push(() => { clearTimeout(timer); dawn.remove(); });
      }
    }
    cleanups.push(() => { document.removeEventListener('click', onClick); document.removeEventListener('change', onChange); });
  }

  function boot() {
    const inits = { player: initPlayer, test: initTest, grammar: initGrammar, cards: initCards, quiz: initQuiz, dictation: initDictation, speak: initSpeak };
    const roots = [...document.querySelectorAll('[data-toeic]')];
    roots.forEach(root => { const fn = inits[root.dataset.toeic]; if (fn) fn(root); });
    initMisc();
    // Rời trang (nav.js thay nội dung) thì dừng đọc và đồng hồ
    const guard = setInterval(() => { if (roots.length && !roots.some(r => r.isConnected)) window.__toeicCleanup(); }, 1000);
    cleanups.push(() => clearInterval(guard));
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
