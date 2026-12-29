/**
 * Life OS — hiệu ứng tương tác (LifeFX)
 *
 *  1. Số đếm chạy khi mở trang, chỉ ở phần tử có data-count-up (XP, chuỗi ngày, số từ).
 *     Không dùng cho tiền hay điểm: số đang chạy là số sai, dễ đọc nhầm
 *  3. "+N XP" bay lên khi XP tăng; hiệu ứng lên cấp kèm pháo giấy
 *  4. Pháo giấy dùng chung: LifeFX.confetti(x, y)
 *  5. Khối nội dung hiện ra lần lượt (trong màn hình) hoặc khi cuộn tới
 *  6. Thanh tiến độ chạy từ 0 bằng lò xo
 *  7. Gợn sóng tại điểm bấm  8. Đánh dấu xong việc (data-done-form)  9. Biểu đồ mọc lần lượt
 *
 * Tôn trọng prefers-reduced-motion: tắt chuyển động, vẫn hiển thị kết quả cuối.
 */
window.LifeFX = (function () {
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  const still = () => reduceMotion.matches;

  // ───────────────────────── 1. Count-up ─────────────────────────
  // Hiểu định dạng Việt Nam: "12.600.000", "3,73", "0,0", "+15", "-250.000"
  function parseVN(token) {
    let m = token.match(/^(\d{1,3}(?:\.\d{3})+)(?:,(\d+))?$/);
    if (m) return { value: parseFloat(m[1].replace(/\./g, '') + (m[2] ? '.' + m[2] : '')), decimals: m[2] ? m[2].length : 0, group: true, sep: ',' };
    m = token.match(/^(\d+)(?:([.,])(\d+))?$/);
    if (m) return { value: parseFloat(m[1] + (m[3] ? '.' + m[3] : '')), decimals: m[3] ? m[3].length : 0, group: false, sep: m[2] || ',' };
    return null;
  }

  function formatVN(n, fmt) {
    let [int, frac] = n.toFixed(fmt.decimals).split('.');
    if (fmt.group) int = int.replace(/\B(?=(\d{3})+(?!\d))/g, '.');
    return frac ? int + fmt.sep + frac : int;
  }

  function countUp(el) {
    // Chỉ đụng vào text node đầu tiên có số, giữ nguyên các thẻ <small> đơn vị
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    let node;
    while ((node = walker.nextNode())) {
      const match = node.nodeValue.match(/\d[\d.,]*/);
      if (!match) continue;
      const fmt = parseVN(match[0]);
      if (!fmt || fmt.value === 0) return;
      const before = node.nodeValue.slice(0, match.index);
      const after = node.nodeValue.slice(match.index + match[0].length);
      const duration = Math.min(1400, 700 + Math.log10(fmt.value + 1) * 120);
      const start = performance.now();
      el.classList.add('is-counting');
      const tick = now => {
        const t = Math.min((now - start) / duration, 1);
        const eased = 1 - Math.pow(1 - t, 4); // easeOutQuart: nhanh rồi chậm dần
        node.nodeValue = before + formatVN(fmt.value * eased, fmt) + after;
        if (t < 1) requestAnimationFrame(tick);
        else { node.nodeValue = before + match[0] + after; el.classList.remove('is-counting'); }
      };
      requestAnimationFrame(tick);
      return;
    }
  }

  function initCountUp() {
    if (still()) return;
    const els = document.querySelectorAll('[data-count-up]');
    if (!('IntersectionObserver' in window)) return els.forEach(countUp);
    const io = new IntersectionObserver(entries => {
      entries.forEach(e => {
        if (!e.isIntersecting) return;
        io.unobserve(e.target);
        // Bắt đầu đếm khi thẻ chứa nó đã nổi lên (theo thứ tự xuất hiện)
        const host = e.target.closest('.fx-in');
        const delay = host ? parseInt(host.style.getPropertyValue('--fx-delay')) || 0 : 0;
        setTimeout(() => countUp(e.target), delay + 150);
      });
    }, { threshold: 0.4 });
    els.forEach(el => io.observe(el));
  }

  // ───────────────────────── 3. Confetti ─────────────────────────
  const COLORS = ['#b9e3f8', '#8ccbea', '#fff0c9', '#ffc83d', '#ddf2d5', '#f9dde5', '#e9e2f8'];
  let canvas, ctx, particles = [], running = false;

  function ensureCanvas() {
    if (canvas) return;
    canvas = document.createElement('canvas');
    canvas.className = 'fx-confetti';
    canvas.setAttribute('aria-hidden', 'true');
    document.body.appendChild(canvas);
    ctx = canvas.getContext('2d');
    const resize = () => {
      const dpr = window.devicePixelRatio || 1;
      canvas.width = innerWidth * dpr;
      canvas.height = innerHeight * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    resize();
    addEventListener('resize', resize);
  }

  function confetti(x = innerWidth / 2, y = innerHeight / 3, count = 90, power = 1) {
    if (still()) return;
    ensureCanvas();
    for (let i = 0; i < count; i++) {
      const angle = Math.random() * Math.PI * 2;
      const speed = (4 + Math.random() * 7) * power;
      particles.push({
        x, y,
        vx: Math.cos(angle) * speed,
        vy: Math.sin(angle) * speed - 5 * power,
        size: 5 + Math.random() * 5,
        rot: Math.random() * Math.PI,
        vr: (Math.random() - 0.5) * 0.3,
        color: COLORS[(Math.random() * COLORS.length) | 0],
        life: 0,
        ttl: (70 + Math.random() * 40) * power,
        round: Math.random() < 0.3,
      });
    }
    if (!running) { running = true; requestAnimationFrame(step); }
  }

  function step() {
    ctx.clearRect(0, 0, innerWidth, innerHeight);
    particles = particles.filter(p => p.life < p.ttl && p.y < innerHeight + 20);
    for (const p of particles) {
      p.life++;
      p.vy += 0.22;          // trọng lực
      p.vx *= 0.985;         // lực cản không khí
      p.x += p.vx;
      p.y += p.vy;
      p.rot += p.vr;
      ctx.save();
      ctx.globalAlpha = Math.max(0, 1 - p.life / p.ttl);
      ctx.translate(p.x, p.y);
      ctx.rotate(p.rot);
      ctx.fillStyle = p.color;
      if (p.round) { ctx.beginPath(); ctx.arc(0, 0, p.size / 2, 0, Math.PI * 2); ctx.fill(); }
      else ctx.fillRect(-p.size / 2, -p.size / 4, p.size, p.size / 2);
      ctx.restore();
    }
    if (particles.length) requestAnimationFrame(step);
    else { running = false; ctx.clearRect(0, 0, innerWidth, innerHeight); }
  }

  // ───────────────────── 4. XP gain / level up ─────────────────────
  function xpAnchor() {
    const meter = document.getElementById('xpMeter');
    const visible = meter && meter.offsetParent !== null && meter.getBoundingClientRect().width > 0;
    const target = visible ? meter : document.querySelector('.topbar-chip');
    if (!target) return { x: innerWidth - 80, y: 60 };
    const r = target.getBoundingClientRect();
    return { x: r.left + r.width / 2, y: r.top };
  }

  function floatText(text, x, y, variant = 'xp') {
    const el = document.createElement('div');
    el.className = 'fx-float fx-float--' + variant;
    el.textContent = text;
    el.setAttribute('role', 'status');
    el.style.left = x + 'px';
    el.style.top = y + 'px';
    document.body.appendChild(el);
    el.addEventListener('animationend', () => el.remove());
    if (still()) setTimeout(() => el.remove(), 1600);
  }

  function xpGain(amount, at) {
    if (!amount) return;
    document.dispatchEvent(new Event('lifeos:xp'));
    const pos = at || xpAnchor();
    floatText('+' + amount + ' XP', pos.x, pos.y, 'xp');
    const meter = document.getElementById('xpMeter');
    if (meter) {
      meter.classList.remove('fx-pulse');
      void meter.offsetWidth; // chạy lại animation
      meter.classList.add('fx-pulse');
    }
  }

  // Thẻ chúc mừng (lên cấp, mở huy hiệu): xếp hàng, thẻ trước đóng rồi mới tới thẻ sau
  const party = [];
  let partying = false;

  function celebrate(card) { party.push(card); if (!partying) nextParty(); }

  function nextParty() {
    const card = party.shift();
    partying = !!card;
    if (!card) return;
    document.dispatchEvent(new Event(card.event));
    const banner = document.createElement('div');
    banner.className = 'fx-levelup';
    banner.setAttribute('role', 'status');
    banner.innerHTML = '<div class="fx-levelup-card"><div class="fx-levelup-icon"></div><div><div class="fx-levelup-title"></div><div class="fx-levelup-sub"></div></div></div>';
    const icon = document.createElement('i');
    icon.className = 'bi ' + card.icon;
    const medal = banner.querySelector('.fx-levelup-icon');
    medal.append(icon);
    if (card.tier) medal.classList.add('mini-medal', 'tier-' + card.tier);
    // Nhãn dán của bạn đồng hành đứng cạnh thẻ (ảnh để nguyên)
    const src = card.friend || document.getElementById('buddy')?.dataset.celebrate.split(' ').sort(() => Math.random() - 0.5)[0];
    if (src) {
      const img = document.createElement('img');
      img.className = 'fx-levelup-friend';
      img.alt = '';
      img.src = src;
      banner.firstChild.append(img);
    }
    banner.querySelector('.fx-levelup-title').textContent = card.title;
    banner.querySelector('.fx-levelup-sub').textContent = card.sub;
    document.body.appendChild(banner);
    confetti(innerWidth / 2, innerHeight * 0.35, card.pieces);
    setTimeout(() => banner.classList.add('is-leaving'), 2600);
    setTimeout(() => { banner.remove(); nextParty(); }, 3100);
  }

  function levelUp(level) {
    celebrate({ event: 'lifeos:level', icon: 'bi-star-fill', title: 'Lên cấp ' + level + '!', sub: 'Hồi 10 HP. Tiếp tục phát huy!', pieces: 160 });
  }

  function gift(text, friend) {
    const [title, ...rest] = text.split(': ');
    celebrate({ event: 'lifeos:gift', icon: 'bi-gift-fill', tier: 'gold', title, sub: rest.join(': '), pieces: 120, friend });
  }

  function badge(text, tier, icon) {
    const [title, ...rest] = text.split(': ');
    celebrate({ event: 'lifeos:badge', icon, tier, title: rest.length ? title : 'Mở khoá huy hiệu', sub: rest.join(': ') || text, pieces: 90 });
  }

  // So XP/level với lần xem trước (lưu theo user trong sessionStorage) để báo phần thưởng
  // cho mọi thao tác, kể cả form gửi đi rồi tải lại trang (tick habit, xong task...).
  function initXPWatcher() {
    const meter = document.getElementById('xpMeter');
    if (!meter) return;
    const key = 'lifeos-xp-' + meter.dataset.user;
    const now = { level: +meter.dataset.level, xp: +meter.dataset.xp };
    let prev = null;
    try { prev = JSON.parse(sessionStorage.getItem(key)); } catch (e) {}
    try { sessionStorage.setItem(key, JSON.stringify(now)); } catch (e) {}
    if (!prev) return;
    // Chờ trang ổn định để vị trí neo đúng
    setTimeout(() => report(prev, now), 350);
  }

  function report(prev, now) {
    if (now.level > prev.level) levelUp(now.level);
    else if (now.level === prev.level && now.xp > prev.xp) xpGain(now.xp - prev.xp);
  }

  /** Gọi sau thao tác AJAX trả về user_xp / user_level mới. */
  function syncXP(xp, level, at) {
    const meter = document.getElementById('xpMeter');
    if (!meter || xp == null) return;
    const prev = { level: +meter.dataset.level, xp: +meter.dataset.xp };
    const now = { level: level == null ? prev.level : +level, xp: +xp };
    meter.dataset.level = now.level;
    meter.dataset.xp = now.xp;
    // Cùng cấp thì cập nhật luôn số và thanh XP trên sidebar (lên cấp thì lần tải sau sẽ đúng)
    const next = +meter.dataset.next;
    if (now.level === prev.level && next) {
      const label = meter.querySelector('.xp-count');
      const bar = meter.querySelector('.progress-bar');
      if (label) label.textContent = now.xp + ' / ' + next + ' XP';
      if (bar) bar.style.width = Math.min(100, (now.xp / next) * 100) + '%';
    }
    try { sessionStorage.setItem('lifeos-xp-' + meter.dataset.user, JSON.stringify(now)); } catch (e) {}
    if (now.level > prev.level) levelUp(now.level);
    else if (now.xp > prev.xp) xpGain(now.xp - prev.xp, at);
  }

  // ───────────── 5. Khối nội dung hiện ra lần lượt ─────────────
  // Khối trong màn hình: nối đuôi nhau theo thứ tự. Khối bên dưới: hiện khi cuộn tới.
  const STAGGER = 35, MAX_DELAY = 200;

  // Không đo vị trí bằng getBoundingClientRect (ép tính layout sớm, chặn lần vẽ đầu):
  // IntersectionObserver báo về sau lần vẽ đầu. Khối đang thấy thì để yên,
  // khối ngoài màn hình mới ẩn đi và chờ cuộn tới.
  function initEntrance() {
    if (!document.documentElement.classList.contains('fx-ready') || !('IntersectionObserver' in window)) return;
    const blocks = document.querySelectorAll('.content-container .row > [class*="col"]:not(.offcanvas-lg)');
    const seen = new WeakSet();
    const io = new IntersectionObserver(entries => {
      let i = 0;
      entries.forEach(e => {
        const el = e.target;
        if (!seen.has(el)) {
          seen.add(el);
          // Dùng toạ độ thật (không tính rootMargin): khối đã ló vào màn hình thì để yên
          if (e.isIntersecting || e.boundingClientRect.top < innerHeight) { io.unobserve(el); return; }
          el.classList.add('fx-wait');
          return;
        }
        if (!e.isIntersecting) return;
        io.unobserve(el);
        el.style.setProperty('--fx-delay', Math.min(i++ * STAGGER, MAX_DELAY) + 'ms');
        el.classList.remove('fx-wait');
        el.classList.add('fx-in');
      });
    }, { rootMargin: '0px 0px -8% 0px' });
    blocks.forEach(el => io.observe(el));
  }

  // ───────────── 6. Thanh tiến độ chạy từ 0 khi cuộn tới ─────────────
  function initProgressBars() {
    if (!document.documentElement.classList.contains('fx-ready') || !('IntersectionObserver' in window)) return;
    // .progress của Bootstrap và các thanh tự vẽ (một <span> con làm phần đã đạt)
    const custom = [...document.querySelectorAll('.tq-progress-bar, .skill-overall-track')];
    custom.forEach(p => p.classList.add('fx-bar'));
    const bars = [...document.querySelectorAll('.progress')].filter(p => !p.closest('.xp-meter')).concat(custom);
    bars.forEach(p => p.classList.add('fx-bar-wait'));
    const io = new IntersectionObserver(entries => {
      entries.filter(e => e.isIntersecting).forEach((e, i) => {
        io.unobserve(e.target);
        const p = e.target;
        // Chờ khối chứa nó hiện ra xong phần lớn rồi mới chạy
        const host = p.closest('.fx-in');
        const base = host ? parseInt(host.style.getPropertyValue('--fx-delay')) || 0 : 0;
        p.style.setProperty('--fx-delay', (base + 250 + i * 60) + 'ms');
        p.classList.add('fx-bar-go');
        requestAnimationFrame(() => requestAnimationFrame(() => p.classList.remove('fx-bar-wait')));
      });
    }, { threshold: 0.2 });
    bars.forEach(p => io.observe(p));
  }

  // ───────────── 7. Gợn sóng tại điểm bấm ─────────────
  const RIPPLE_TARGETS = '.btn, .sidebar-link, .bottom-nav a, .icon-btn';

  function initRipple() {
    document.addEventListener('pointerdown', e => {
      if (still() || e.button !== 0) return;
      const target = e.target.closest(RIPPLE_TARGETS);
      if (!target || target.disabled) return;
      let host = target.querySelector(':scope > .fx-ripple-host');
      if (!host) {
        host = document.createElement('span');
        host.className = 'fx-ripple-host';
        host.setAttribute('aria-hidden', 'true');
        target.prepend(host);
      }
      const r = target.getBoundingClientRect();
      const size = Math.max(r.width, r.height) * 2.4;
      const dot = document.createElement('span');
      dot.className = 'fx-ripple';
      dot.style.width = dot.style.height = size + 'px';
      dot.style.left = (e.clientX - r.left) + 'px';
      dot.style.top = (e.clientY - r.top) + 'px';
      host.appendChild(dot);
      dot.addEventListener('animationend', () => dot.remove());
    }, { passive: true });
  }

  // ───────────── 8. Đánh dấu xong: tick, gạch ngang, hạt sáng rồi mới gửi form ─────────────
  // Form có data-done-form (task, thói quen). Máy chủ vẫn là nơi ghi nhận và cộng XP;
  // khoá form trong lúc chạy hiệu ứng nên bấm liên tiếp chỉ gửi một lần.
  function initDoneForms() {
    document.addEventListener('submit', e => {
      const form = e.target.closest('[data-done-form]');
      if (!form || e.defaultPrevented) return;
      if (form.classList.contains('is-finishing')) { e.preventDefault(); return; }
      const btn = form.querySelector('button');
      if (still() || !btn || btn.matches('.is-done, .btn-success')) return; // bỏ tick: gửi luôn
      e.preventDefault();
      document.dispatchEvent(new Event('lifeos:done'));
      form.classList.add('is-finishing');
      form.closest('.today-row, .timeline-item, .gift-card')?.classList.add('is-finishing');
      const r = (btn.querySelector('.habit-ring-art') || btn).getBoundingClientRect();
      confetti(r.left + r.width / 2, r.top + r.height / 2, 22);
      setTimeout(() => form.submit(), 480);
    });
    // Quay lại bằng nút Back: trang lấy từ bộ nhớ đệm, mở khoá các form
    addEventListener('pageshow', e => {
      if (e.persisted) document.querySelectorAll('.is-finishing').forEach(el => el.classList.remove('is-finishing'));
    });
  }

  // ───────────── 10. Bầu trời trang Hôm nay: nghiêng theo con trỏ, chạm vào trời thì toé sao ─────────────
  function initSky() {
    const hero = document.querySelector('.today-hero');
    if (!hero || still()) return;
    let frame = 0;
    hero.addEventListener('pointermove', e => {
      if (frame || e.pointerType === 'touch') return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        const r = hero.getBoundingClientRect();
        hero.style.setProperty('--px', ((e.clientX - r.left) / r.width - 0.5).toFixed(3));
        hero.style.setProperty('--py', ((e.clientY - r.top) / r.height - 0.5).toFixed(3));
      });
    }, { passive: true });
    hero.addEventListener('pointerleave', () => { hero.style.removeProperty('--px'); hero.style.removeProperty('--py'); });
    hero.addEventListener('click', e => { if (!e.target.closest('a, button')) confetti(e.clientX, e.clientY, 26, 0.7); });
  }

  // ───────────── 11. Toé vài hạt màu khi bấm nút chính ─────────────
  function initSparkle() {
    document.addEventListener('click', e => {
      const el = e.target.closest('.btn-primary, .quest-tile, .theme-tile, .room-item, .buddy-face');
      if (!el || !e.clientX || document.querySelector('[data-focus]')) return; // đang học hoặc bấm bằng bàn phím
      confetti(e.clientX, e.clientY, 9, 0.45);
    });
  }

  // ───────────── 12. Hạt trôi sau nội dung: bật/tắt trong menu Giao diện, nhớ theo thiết bị ─────────────
  function initAmbient() {
    const toggle = document.getElementById('ambientToggle');
    if (!toggle) return;
    let on = true;
    try { on = localStorage.getItem('lifeos-ambient') !== 'off'; } catch (e) {}
    const render = () => {
      document.documentElement.classList.toggle('no-ambient', !on);
      toggle.setAttribute('aria-checked', String(on));
    };
    toggle.addEventListener('click', () => {
      on = !on;
      try { localStorage.setItem('lifeos-ambient', on ? '' : 'off'); } catch (e) {}
      render();
    });
    render();
  }

  // ───────────── 9. Biểu đồ: cột/điểm mọc lên lần lượt ─────────────
  // Đặt mặc định ngay (không chờ DOMContentLoaded) vì các trang tạo chart ở block extra_js.
  if (window.Chart && !still()) {
    Chart.defaults.animation = {
      duration: 600,
      easing: 'easeOutQuart',
      delay(ctx) {
        if (ctx.type !== 'data' || ctx.mode !== 'default' || ctx.dropped) return 0;
        ctx.dropped = true;
        return ctx.dataIndex * 25 + ctx.datasetIndex * 60;
      },
    };
  }

  // Trang dựng sẵn (prerender) chưa hiển thị: đợi lúc người dùng thật sự mở
  // rồi mới chạy hiệu ứng, nếu không hiệu ứng đã chạy xong trong nền.
  const whenShown = fn => document.prerendering
    ? document.addEventListener('prerenderingchange', fn, { once: true })
    : fn();

  // Lịch sử theo ngày cuộn ngang trên màn hình hẹp: mở ra ở phía mới nhất
  function initScrollEnd() {
    document.querySelectorAll('[data-scroll-end]').forEach(el => { el.scrollLeft = el.scrollWidth; });
  }

  // Hiệu ứng gắn vào phần nội dung: chạy lại mỗi khi nav.js thay nội dung trang
  function initPage() {
    initEntrance();
    initCountUp();
    initProgressBars();
    initSky();
    initScrollEnd();
    document.dispatchEvent(new Event('lifeos:page'));
  }

  document.addEventListener('DOMContentLoaded', () => whenShown(() => {
    initPage();
    initXPWatcher();
    initRipple();
    initDoneForms();
    initSparkle();
    initAmbient();
  }));

  return { confetti, xpGain, levelUp, badge, gift, syncXP, floatText, countUp, initPage };
})();
