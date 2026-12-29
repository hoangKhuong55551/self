/**
 * Life OS — bạn đồng hành ở góc màn hình.
 *
 * Nghe các sự kiện do fx.js / app.js phát ra (lifeos:xp, lifeos:level, lifeos:badge, lifeos:gift, lifeos:theme,
 * lifeos:toast, lifeos:page)
 * rồi đổi ảnh và nói một câu ngắn. Chỉ tự lên tiếng khi người dùng vừa làm được gì đó,
 * còn lời chào và lời nhắc nghỉ hiện tối đa một lần (mỗi ngày / mỗi phiên) để không làm phiền.
 * Trạng thái ẩn/hiện nhớ theo thiết bị: '' (hiện) | 'mini' (thu nhỏ) | 'off' (tắt ở menu Giao diện).
 */
(function () {
  const root = document.getElementById('buddy');
  if (!root) return;
  const img = root.querySelector('img');
  const bubble = document.getElementById('buddyBubble');
  const minBtn = document.getElementById('buddyMin');
  const toggle = document.getElementById('buddyToggle');

  // Bậc cao hơn được ưu tiên: đang mừng lên cấp thì "+15 XP" không chen vào
  const MOODS = {
    tap: { rank: 1, face: 'any', lines: ['Mình ở đây nè!', 'Hôm nay bạn thấy thế nào?', 'Uống nước chưa đó?', 'Từng chút một thôi nhé.', 'Có mình đi cùng bạn mà.'] },
    morning: { rank: 1, face: 'hello', lines: ['Chào buổi sáng! Bắt đầu từ việc nhỏ nhất nhé.', 'Ngày mới rồi, cùng cố gắng nha!'] },
    day: { rank: 1, face: 'cheer', lines: ['Bạn quay lại rồi! Làm tiếp nhé.', 'Cố thêm chút nữa thôi!'] },
    night: { rank: 1, face: 'sleepy', lines: ['Tối rồi, nhớ ngủ sớm nhé.', 'Hôm nay bạn vất vả rồi.'] },
    study: { rank: 1, face: 'cheer', lines: ['Cùng cố gắng thêm một chút nhé!', 'Mỗi ngày vài từ là nhớ lâu lắm.', 'Học xong bài này rồi nghỉ nha!'] },
    money: { rank: 1, face: 'cheer', lines: ['Ghi lại khoản nhỏ thôi cũng giúp nhiều đó.', 'Hôm nay ví mình thế nào rồi?'] },
    work: { rank: 1, face: 'happy', lines: ['Chọn một việc dễ nhất làm trước nhé!', 'Mình làm cùng bạn nè.'] },
    library: { rank: 1, face: 'rest', lines: ['Hôm nay đọc vài trang không?', 'Có gì hay kể mình nghe với!'] },
    social: { rank: 1, face: 'hello', lines: ['Ghé thăm bạn bè chút nào!', 'Có ai đang chờ bạn đó.'] },
    rest: { rank: 1, face: 'rest', lines: ['Bạn có muốn nghỉ một chút không?', 'Ăn gì đó rồi làm tiếp nhé.'] },
    error: { rank: 2, face: 'sad', lines: ['Ơ, có gì đó chưa ổn. Thử lại nhé.', 'Không sao, mình làm lại nha.'] },
    xp: { rank: 2, face: 'happy', lines: ['Bạn làm tốt lắm!', 'Thêm một việc nữa xong rồi!', 'Giỏi quá đi!', 'Cứ thế này nhé!'] },
    allDone: { rank: 3, face: 'cheer', lines: ['Xong hết nhiệm vụ hôm nay rồi!', 'Hôm nay chúng ta đã làm rất tốt!'] },
    gift: { rank: 3, face: 'celebrate', lines: ['Có gì trong hộp vậy ta?', 'Quà của bạn nè, xứng đáng lắm!'] },
    badge: { rank: 3, face: 'celebrate', lines: ['Có huy hiệu mới kìa!', 'Thêm một huy hiệu vào bộ sưu tập!'] },
    streak: { rank: 3, face: 'cheer', lines: ['{n} ngày liên tiếp rồi, giỏi quá!', 'Chuỗi {n} ngày! Mai mình gặp lại nhé.'] },
    level: { rank: 4, face: 'celebrate', lines: ['Lên cấp rồi! Chúc mừng bạn!', 'Wow, cấp mới luôn!'] },
  };
  // Lời chào khi ghé từng khu, mỗi khu một lần một ngày
  const AREAS = { english: 'study', toeic: 'study', academic: 'study', finance: 'money', productivity: 'work', library: 'library', social: 'social' };
  const SHOW_MS = 5000, IDLE_MS = 15 * 60 * 1000;

  const store = {
    get(area, key) { try { return area().getItem(key) || ''; } catch (e) { return ''; } },
    set(area, key, value) { try { area().setItem(key, value); } catch (e) {} },
  };
  const local = () => localStorage, session = () => sessionStorage;
  const today = () => new Date().toLocaleDateString('sv');
  const hour = () => new Date().getHours();

  let state = store.get(local, 'lifeos-buddy');
  let rank = 0, timer = null, lastLine = '';

  const restFace = () => (hour() >= 21 || hour() < 5 ? 'sleepy' : 'hello');
  const face = name => {
    // Mỗi tình huống có thể có nhiều ảnh: chọn ngẫu nhiên, tránh lặp ảnh đang hiện
    const pool = (name === 'any' ? Object.values(root.dataset).join(' ') : root.dataset[name]).split(' ');
    const now = img.getAttribute('src');
    const fresh = pool.filter(src => src !== now);
    img.src = (fresh.length ? fresh : pool)[Math.floor(Math.random() * (fresh.length || pool.length))];
  };

  function render() {
    root.hidden = state === 'off';
    root.classList.toggle('is-mini', state === 'mini');
    const label = state === 'mini' ? 'Mở bạn đồng hành' : 'Trò chuyện với bạn đồng hành';
    document.getElementById('buddyFace').setAttribute('aria-label', label);
    toggle?.setAttribute('aria-checked', String(state !== 'off'));
    if (state !== 'off' && !img.getAttribute('src')) face(restFace());
  }

  function quiet() {
    clearTimeout(timer);
    rank = 0;
    root.classList.remove('is-talking');
    if (state !== 'off') face(restFace());
  }

  function setState(next) {
    state = next;
    store.set(local, 'lifeos-buddy', next);
    quiet();
    render();
  }

  /** Trả về true nếu đã nói; false khi đang tắt, thu nhỏ hoặc đang nói chuyện quan trọng hơn. */
  function say(name, n = '') {
    const mood = MOODS[name];
    if (state || mood.rank < rank || document.querySelector('[data-focus]')) return false;
    const pool = mood.lines.filter(l => l !== lastLine);
    lastLine = pool[Math.floor(Math.random() * pool.length)];
    clearTimeout(timer);
    rank = mood.rank;
    face(mood.face);
    bubble.textContent = lastLine.replace('{n}', n);
    root.classList.add('is-talking');
    timer = setTimeout(quiet, SHOW_MS);
    return true;
  }

  function once(area, key, mark, name, n) {
    if (store.get(area, key) === mark || !say(name, n)) return false;
    store.set(area, key, mark);
    return true;
  }

  function onPage() {
    const done = document.querySelector('[data-quests-all-done]');
    const streak = document.querySelector('[data-streak-milestone]')?.dataset.streakMilestone;
    if (done && once(local, 'lifeos-buddy-done', today(), 'allDone')
      || streak && once(local, 'lifeos-buddy-streak', today() + ':' + streak, 'streak', streak)) {
      window.LifeFX?.confetti(innerWidth / 2, innerHeight / 3, 120);
    } else if (AREAS[location.pathname.split('/')[1]]) {
      const mood = AREAS[location.pathname.split('/')[1]];
      once(local, 'lifeos-buddy-' + mood, today(), mood);
    } else if (location.pathname === '/') once(local, 'lifeos-buddy-hello', today(), hour() < 11 ? 'morning' : hour() < 18 ? 'day' : 'night');
  }

  document.getElementById('buddyFace').addEventListener('click', () => (state === 'mini' ? setState('') : say('tap')));
  minBtn.addEventListener('click', () => setState('mini'));
  toggle?.addEventListener('click', () => setState(state === 'off' ? '' : 'off'));

  document.addEventListener('lifeos:xp', () => say('xp'));
  document.addEventListener('lifeos:level', () => say('level'));
  document.addEventListener('lifeos:badge', () => say('badge'));
  document.addEventListener('lifeos:gift', () => say('gift'));
  document.addEventListener('lifeos:theme', e => { root.dataset.hello = e.detail.friend; quiet(); });
  document.addEventListener('lifeos:page', onPage);
  document.addEventListener('lifeos:toast', e => {
    if (e.detail.type === 'danger') say('error');
    else if (e.detail.message.startsWith('🏅')) say('badge');
  });

  // Điện thoại: tránh sang bên khi đang cuộn để không che nội dung (main.css .is-scrolling)
  let scrolling;
  addEventListener('scroll', () => {
    root.classList.add('is-scrolling');
    clearTimeout(scrolling);
    scrolling = setTimeout(() => root.classList.remove('is-scrolling'), 700);
  }, { passive: true });

  // Ngồi lâu không thao tác: rủ nghỉ một lần mỗi phiên
  let idle;
  const wake = () => { clearTimeout(idle); idle = setTimeout(() => once(session, 'lifeos-buddy-rest', '1', 'rest'), IDLE_MS); };
  ['pointerdown', 'keydown'].forEach(t => document.addEventListener(t, wake, { passive: true }));
  wake();
  render();
})();
