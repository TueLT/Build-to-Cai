/**
 * Thông báo hệ thống của trình duyệt (Spec 140 §5, D9): quyền theo từng trình duyệt (Notification API), còn bật/tắt
 * theo kênh × nhóm lưu ở server theo tài khoản. Xin quyền chỉ khi người dùng tự bật trong Cài đặt (không hỏi lúc vào
 * trang). Trình duyệt không có Notification API (Safari iOS ngoài app cài vào màn hình chính) → `unsupported`.
 */
import { useSyncExternalStore } from 'react';

export type BrowserNotificationPermission = NotificationPermission | 'unsupported';

export function browserNotificationPermission(): BrowserNotificationPermission {
  if (typeof window === 'undefined' || !('Notification' in window)) return 'unsupported';
  return window.Notification.permission;
}

const listeners = new Set<() => void>();
const emit = () => { for (const listener of [...listeners]) listener(); };

export async function requestBrowserNotificationPermission(): Promise<BrowserNotificationPermission> {
  if (browserNotificationPermission() === 'unsupported') return 'unsupported';
  try {
    await window.Notification.requestPermission();
  } finally {
    emit();
  }
  return browserNotificationPermission();
}

/** Quyền có thể đổi trong cài đặt trình duyệt: đọc lại khi quay lại tab. */
function subscribe(listener: () => void) {
  listeners.add(listener);
  window.addEventListener('focus', listener);
  document.addEventListener('visibilitychange', listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener('focus', listener);
    document.removeEventListener('visibilitychange', listener);
  };
}

export function useBrowserNotificationPermission(): BrowserNotificationPermission {
  return useSyncExternalStore(subscribe, browserNotificationPermission, () => 'unsupported');
}

/** Người dùng đang không nhìn cAI: tab ẩn hoặc cửa sổ khác đang ở trên. */
export function userIsAway(): boolean {
  return document.visibilityState === 'hidden' || !document.hasFocus();
}

export interface SystemNotice {
  title: string; body: string; tag: string; onClick: () => void;
  /** Đường dẫn mở khi bấm thông báo hiện qua service worker (`public/sw.js`, Spec 168), vd `/notifications/<id>`. */
  url?: string;
}

/**
 * Hiện một thông báo hệ thống. Chrome Android không cho `new Notification()` trong trang (chỉ qua service worker),
 * nên lỗi thì thử service worker đã đăng ký; không có thì bỏ qua (chuông trong app vẫn có).
 */
export async function showSystemNotice(notice: SystemNotice): Promise<void> {
  if (browserNotificationPermission() !== 'granted') return;
  const options: NotificationOptions = { body: notice.body, tag: notice.tag, icon: '/icon-192.png',
    data: { url: notice.url ?? '/' } };
  try {
    const shown = new window.Notification(notice.title, options);
    shown.onclick = () => { window.focus(); notice.onClick(); shown.close(); };
  } catch {
    const registration = await navigator.serviceWorker?.getRegistration().catch(() => undefined);
    await registration?.showNotification(notice.title, options).catch(() => undefined);
  }
}
