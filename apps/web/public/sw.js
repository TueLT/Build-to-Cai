/*
 * Service worker của cAI (Spec 168 §4): chỉ hiện web push và mở cAI khi bấm thông báo. Không cache, không chặn request,
 * nên app vẫn tải như không có service worker.
 *
 * Payload (backend/notify/push.py): {title, body, url, tag}. `url` là đường dẫn trong app (`/notifications/<id>`): app
 * đánh dấu đọc rồi mở đúng chỗ như bấm trong chuông. Cùng `tag` với thông báo trong trang (BrowserNotifier) nên hệ điều
 * hành thay thông báo cũ thay vì hiện hai cái.
 */
self.addEventListener('install', () => { self.skipWaiting(); });
self.addEventListener('activate', (event) => { event.waitUntil(self.clients.claim()); });

function appPath(value) {
  return typeof value === 'string' && value.startsWith('/') && !value.startsWith('//') ? value : '/';
}

self.addEventListener('push', (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch {
    data = {};
  }
  const title = typeof data.title === 'string' && data.title ? data.title : 'cAI';
  const options = {
    body: typeof data.body === 'string' ? data.body : '',
    icon: '/icon-192.png',
    badge: '/icon-192.png',
    data: { url: appPath(data.url) },
  };
  if (typeof data.tag === 'string' && data.tag) options.tag = data.tag;
  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const path = appPath(event.notification.data && event.notification.data.url);
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
    const open = windows.find((client) => new URL(client.url).origin === self.location.origin);
    if (open) {
      // Tab cAI đang mở: đưa lên trước và để app điều hướng trong trang (không tải lại).
      await open.focus();
      open.postMessage({ type: 'cai:open', path });
      return;
    }
    await self.clients.openWindow(new URL(path, self.location.origin).href);
  })());
});
