/* Life OS service worker: network-first, cache chỉ dùng khi mất mạng. */
{% url 'admin:index' as admin_url %}const ADMIN_PREFIX = '{{ admin_url|escapejs }}';
{% url 'login' as login_url %}const LOGIN_PATH = '{{ login_url|escapejs }}';
// Hai kho riêng: file tĩnh giống nhau với mọi người, còn PAGES chứa trang của người đang đăng nhập
// (số dư, ghi chú, tin nhắn...) nên phải xoá được riêng khi người đó đăng xuất.
const CACHE = 'lifeos-static-v5';
const PAGES = 'lifeos-pages-v5';
const OFFLINE_URL = '/offline/';
const PRECACHE = [OFFLINE_URL, '/static/icons/icon-192.png'];

self.addEventListener('install', event => {
  event.waitUntil(caches.open(CACHE).then(cache => cache.addAll(PRECACHE)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', event => {
  event.waitUntil(
    // Navigation preload: gửi request trang song song lúc service worker khởi động
    (self.registration.navigationPreload ? self.registration.navigationPreload.enable() : Promise.resolve())
      .then(() => caches.keys())
      .then(keys => Promise.all(keys.filter(k => k !== CACHE && k !== PAGES).map(k => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

// Thông báo đẩy (nhắc việc) từ máy chủ
self.addEventListener('push', event => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch (e) { data = { body: event.data && event.data.text() }; }
  event.waitUntil(self.registration.showNotification(data.title || 'Life OS', {
    body: data.body || '',
    tag: data.tag || undefined,
    icon: '/static/icons/icon-192.png',
    badge: '/static/icons/icon-192.png',
    data: { url: data.url || '/' },
  }));
});

// Bấm vào thông báo: mở (hoặc chuyển tới) trang liên quan
self.addEventListener('notificationclick', event => {
  event.notification.close();
  const target = new URL(event.notification.data?.url || '/', self.location.origin).href;
  event.waitUntil(clients.matchAll({ type: 'window', includeUncontrolled: true }).then(list => {
    for (const client of list) {
      if (client.url.startsWith(self.location.origin) && 'focus' in client) {
        client.navigate(target);
        return client.focus();
      }
    }
    return clients.openWindow(target);
  }));
});

// Trang đăng nhập được mở = không còn ai đăng nhập trên máy này (vừa đăng xuất, hết phiên, xoá tài khoản):
// bỏ hết các trang đã lưu để người dùng máy sau đó không mở lại được dữ liệu của người trước khi mất mạng.
const forgetPages = () => caches.delete(PAGES);

self.addEventListener('fetch', event => {
  const request = event.request;
  const url = new URL(request.url);

  // Chỉ xử lý GET cùng origin, bỏ qua admin và các API JSON
  if (request.method !== 'GET' || url.origin !== location.origin) return;
  if (url.pathname.startsWith(ADMIN_PREFIX) || url.pathname.startsWith('/search/') ||
      url.pathname.startsWith('/export/') || url.pathname.endsWith('/lookup/') ||
      url.pathname.startsWith('/social/chat/file/')) return; // ảnh/file trong tin nhắn: không giữ bản sao offline

  // File tĩnh có ?v= (main.css, app.js, fx.js...) đổi tên khi đổi nội dung: lấy thẳng từ cache,
  // khỏi tải lại mỗi lần chuyển trang (chúng chặn lần vẽ đầu tiên).
  if (url.pathname.startsWith('/static/') && url.searchParams.has('v')) {
    event.respondWith(caches.open(CACHE).then(cache => cache.match(request).then(cached =>
      cached || fetch(request).then(response => {
        if (response.ok) cache.put(request, response.clone());
        return response;
      })
    )));
    return;
  }

  const isPage = request.mode === 'navigate';
  const network = isPage
    ? Promise.resolve(event.preloadResponse).then(r => r || fetch(request))
    : fetch(request);

  event.respondWith(
    network
      .then(response => {
        // Máy chủ đưa về trang đăng nhập (mở thẳng, hoặc bị chuyển hướng tới vì đã hết phiên)
        const loggedOut = isPage && (url.pathname === LOGIN_PATH ||
          (response.redirected && new URL(response.url).pathname === LOGIN_PATH));
        if (loggedOut) {
          event.waitUntil(forgetPages());
          return response;
        }
        // Lưu bản mới nhất của trang và static để dùng khi offline
        if (response.ok && (isPage || url.pathname.startsWith('/static/'))) {
          const copy = response.clone();
          event.waitUntil(caches.open(isPage ? PAGES : CACHE).then(cache => cache.put(request, copy)));
        }
        return response;
      })
      .catch(() => caches.match(request).then(cached =>
        cached || (request.mode === 'navigate' ? caches.match(OFFLINE_URL) : Response.error())
      ))
  );
});
