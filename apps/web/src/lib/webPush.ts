/**
 * Web push (Spec 168 §4): thiết bị này nhận thông báo của cAI cả khi không mở tab. Service worker `/sw.js` hiện thông báo;
 * server chỉ gửi khi người dùng không đang xem cAI (hiện diện, `lib/presence.ts`).
 *
 * - Đăng ký với dịch vụ push của trình duyệt bằng khóa VAPID công khai của server (`GET /push/config`), rồi gửi endpoint +
 *   khóa của thiết bị lên server (`POST /push/subscriptions`). Server trả `subscription_id`; nhớ ở trình duyệt để biết
 *   dòng nào là "thiết bị này" và để gỡ khi đăng xuất.
 * - iPhone/iPad: chỉ có web push khi cAI đã được thêm vào Màn hình chính (iOS 16.4+); `pushSupport` báo `ios_home_screen`.
 */
import { ApiError, subscribePushDevice, unsubscribePushDevice, type CallOptions } from '../api/client';

export type PushSupport = 'supported' | 'unsupported' | 'ios_home_screen';

const STORAGE_PREFIX = 'cai.pushSubscription:';
// Người dùng đã gỡ thiết bị này: không tự đăng ký lại khi tải trang, tới khi họ bấm nhận trên thiết bị này.
const DECLINED_PREFIX = 'cai.pushDeclined:';
const SERVICE_WORKER_URL = '/sw.js';
/** Sự kiện trên `window` khi danh sách thiết bị nhận push của tài khoản đổi (Cài đặt đọc lại). */
export const PUSH_DEVICES_CHANGED = 'cai:push-devices-changed';
const devicesChanged = () => window.dispatchEvent(new Event(PUSH_DEVICES_CHANGED));

function isIos(): boolean {
  const platform = navigator.platform ?? '';
  return /iPad|iPhone|iPod/.test(navigator.userAgent) || (platform === 'MacIntel' && navigator.maxTouchPoints > 1);
}

function isStandalone(): boolean {
  return window.matchMedia?.('(display-mode: standalone)').matches
    || (navigator as Navigator & { standalone?: boolean }).standalone === true;
}

export function pushSupport(): PushSupport {
  if (typeof window === 'undefined') return 'unsupported';
  if ('serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window) return 'supported';
  return isIos() && !isStandalone() ? 'ios_home_screen' : 'unsupported';
}

/** Đăng ký service worker một lần mỗi lần tải trang (bấm thông báo push cần nó kể cả khi người dùng chưa bật push). */
export function registerServiceWorker(): Promise<ServiceWorkerRegistration | undefined> {
  if (typeof navigator === 'undefined' || !('serviceWorker' in navigator)) return Promise.resolve(undefined);
  return navigator.serviceWorker.register(SERVICE_WORKER_URL).catch(() => undefined);
}

export function urlBase64ToUint8Array(value: string): Uint8Array<ArrayBuffer> {
  const base64 = (value + '='.repeat((4 - (value.length % 4)) % 4)).replace(/-/g, '+').replace(/_/g, '/');
  const raw = atob(base64);
  const bytes = new Uint8Array(new ArrayBuffer(raw.length));
  for (let index = 0; index < raw.length; index += 1) bytes[index] = raw.charCodeAt(index);
  return bytes;
}

function sameKey(current: ArrayBuffer | null | undefined, wanted: Uint8Array): boolean {
  if (!current) return false;
  const bytes = new Uint8Array(current);
  return bytes.length === wanted.length && bytes.every((byte, index) => byte === wanted[index]);
}

/** Nhãn để người dùng nhận ra thiết bị trong danh sách: trình duyệt · hệ điều hành. Không gửi user agent đầy đủ. */
export function deviceLabel(userAgent: string = navigator.userAgent): string {
  const browser = /Edg\//.test(userAgent) ? 'Edge'
    : /OPR\//.test(userAgent) ? 'Opera'
      : /Firefox\//.test(userAgent) ? 'Firefox'
        : /Chrome\//.test(userAgent) ? 'Chrome'
          : /Safari\//.test(userAgent) ? 'Safari' : 'Trình duyệt';
  const system = /iPhone|iPad|iPod/.test(userAgent) ? 'iOS'
    : /Android/.test(userAgent) ? 'Android'
      : /Windows/.test(userAgent) ? 'Windows'
        : /Mac OS X|Macintosh/.test(userAgent) ? 'macOS'
          : /Linux/.test(userAgent) ? 'Linux' : '';
  return system ? `${browser} · ${system}` : browser;
}

function storageKey(devUser: string): string {
  return `${STORAGE_PREFIX}${devUser}`;
}

export function thisDeviceSubscriptionId(devUser: string): string | null {
  try {
    return window.localStorage.getItem(storageKey(devUser));
  } catch {
    return null;
  }
}

function rememberSubscription(devUser: string, subscriptionId: string | null): void {
  try {
    if (subscriptionId) window.localStorage.setItem(storageKey(devUser), subscriptionId);
    else window.localStorage.removeItem(storageKey(devUser));
  } catch { /* trình duyệt chặn storage: chỉ mất dấu "thiết bị này" */ }
}

export function pushDeclinedOnThisDevice(devUser: string): boolean {
  try {
    return window.localStorage.getItem(`${DECLINED_PREFIX}${devUser}`) === '1';
  } catch {
    return false;
  }
}

function setDeclined(devUser: string, declined: boolean): void {
  try {
    if (declined) window.localStorage.setItem(`${DECLINED_PREFIX}${devUser}`, '1');
    else window.localStorage.removeItem(`${DECLINED_PREFIX}${devUser}`);
  } catch { /* như trên */ }
}

/**
 * Đăng ký thiết bị này nhận push (quyền thông báo phải đã cho phép). Gọi lại an toàn: cùng endpoint thì server cập nhật
 * dòng cũ; khóa VAPID của server đổi thì hủy đăng ký cũ và đăng ký lại.
 */
export async function enablePushOnThisDevice(publicKey: string, options: CallOptions): Promise<string> {
  const registration = (await registerServiceWorker()) && await navigator.serviceWorker.ready;
  if (!registration) throw new Error('service worker unavailable');
  const applicationServerKey = urlBase64ToUint8Array(publicKey);
  let subscription = await registration.pushManager.getSubscription();
  if (subscription && !sameKey(subscription.options.applicationServerKey, applicationServerKey)) {
    await subscription.unsubscribe();
    subscription = null;
  }
  subscription ??= await registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey });
  const json = subscription.toJSON();
  const saved = await subscribePushDevice({
    endpoint: subscription.endpoint,
    keys: { p256dh: json.keys?.p256dh ?? '', auth: json.keys?.auth ?? '' },
    label: deviceLabel(),
  }, options);
  rememberSubscription(options.devUser, saved.subscription_id);
  setDeclined(options.devUser, false);
  devicesChanged();
  return saved.subscription_id;
}

/** Gỡ một thiết bị khỏi tài khoản; là thiết bị này thì hủy luôn đăng ký với dịch vụ push của trình duyệt. */
export async function removePushDevice(subscriptionId: string, options: CallOptions): Promise<void> {
  await unsubscribePushDevice(subscriptionId, options).catch((cause: unknown) => {
    // Đã không còn ở server (dịch vụ push báo hủy, hoặc gỡ ở tab khác): coi như đã gỡ.
    if (!(cause instanceof ApiError && cause.status === 404)) throw cause;
  });
  devicesChanged();
  if (thisDeviceSubscriptionId(options.devUser) !== subscriptionId) return;
  rememberSubscription(options.devUser, null);
  setDeclined(options.devUser, true);
  const registration = await navigator.serviceWorker?.getRegistration().catch(() => undefined);
  await (await registration?.pushManager.getSubscription())?.unsubscribe().catch(() => undefined);
}

/** Đăng xuất: thiết bị này thôi nhận push của tài khoản vừa đăng xuất (máy dùng chung). Lỗi bỏ qua. */
export async function forgetPushOnLogout(options: CallOptions): Promise<void> {
  const subscriptionId = thisDeviceSubscriptionId(options.devUser);
  if (!subscriptionId) return;
  await removePushDevice(subscriptionId, options).catch(() => undefined);
  rememberSubscription(options.devUser, null);
  setDeclined(options.devUser, false); // đăng nhập lại thì nhận lại như trước
}
