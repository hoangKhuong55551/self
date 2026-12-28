/**
 * Life OS — âm thanh nhỏ khi bấm nút, xong việc, nhận XP, lên cấp, mở quà. Mặc định TẮT.
 * Âm được tạo bằng Web Audio nên không phải tải file. Bật/tắt trong menu Giao diện, nhớ theo thiết bị.
 */
(function () {
  const toggle = document.getElementById('soundToggle');
  if (!toggle) return;
  const VOLUME = 0.05;
  let on = false, ctx = null;
  try { on = localStorage.getItem('lifeos-sound') === 'on'; } catch (e) {}

  // Mỗi âm là dãy [tần số Hz, lúc bắt đầu, độ dài] tính bằng giây
  const SOUNDS = {
    click: [[660, 0, 0.05]],
    done: [[523, 0, 0.09], [784, 0.08, 0.16]],
    xp: [[784, 0, 0.08], [1047, 0.08, 0.16]],
    notify: [[587, 0, 0.12]],
    gift: [[523, 0, 0.1], [659, 0.1, 0.1], [784, 0.2, 0.1], [1047, 0.3, 0.3]],
    level: [[523, 0, 0.12], [659, 0.12, 0.12], [784, 0.24, 0.12], [1047, 0.36, 0.4]],
  };
  let last = 0;

  async function play(name) {
    if (!on || document.hidden) return;
    // Nhiều sự kiện dồn cùng lúc (XP, huy hiệu, thông báo): chỉ phát âm đầu tiên, trừ lên cấp và quà
    const now = Date.now();
    if (now - last < 250 && name !== 'level' && name !== 'gift') return;
    last = now;
    ctx = ctx || new (window.AudioContext || window.webkitAudioContext)();
    // Trình duyệt chặn âm thanh tới khi có thao tác đầu tiên trên trang: bỏ qua, không dồn lại phát sau
    if (ctx.state !== 'running') {
      ctx.resume();
      await new Promise(r => setTimeout(r, 60));
      if (ctx.state !== 'running') return;
    }
    SOUNDS[name].forEach(([freq, start, length]) => {
      const osc = ctx.createOscillator(), gain = ctx.createGain(), at = ctx.currentTime + start;
      osc.type = 'sine';
      osc.frequency.value = freq;
      gain.gain.setValueAtTime(0, at);
      gain.gain.linearRampToValueAtTime(VOLUME, at + 0.012);
      gain.gain.exponentialRampToValueAtTime(0.0001, at + length);
      osc.connect(gain).connect(ctx.destination);
      osc.start(at);
      osc.stop(at + length + 0.02);
    });
  }

  const render = () => toggle.setAttribute('aria-checked', String(on));
  toggle.addEventListener('click', () => {
    on = !on;
    try { localStorage.setItem('lifeos-sound', on ? 'on' : ''); } catch (e) {}
    render();
    play('done');
  });
  document.addEventListener('click', e => { if (e.target.closest('.btn, .icon-btn, .room-item')) play('click'); });
  for (const name of ['done', 'xp', 'level', 'gift']) document.addEventListener('lifeos:' + name, () => play(name));
  document.addEventListener('lifeos:badge', () => play('gift'));
  document.addEventListener('lifeos:toast', () => play('notify'));
  render();
})();
