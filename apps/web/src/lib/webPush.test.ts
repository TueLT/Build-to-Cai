import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { errorResponse, jsonResponse, stubFetch } from '../test/apiStub';
import {
  deviceLabel, enablePushOnThisDevice, forgetPushOnLogout, PUSH_DEVICES_CHANGED, pushDeclinedOnThisDevice, pushSupport,
  removePushDevice, thisDeviceSubscriptionId, urlBase64ToUint8Array,
} from './webPush';

/** Khóa công khai của RFC 8291 Appendix A (65 byte, base64url) — vector công khai, không phải khóa thật. */
const PUBLIC_KEY = 'BP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A8';
const OTHER_KEY = 'BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4'; // gitleaks:allow
const USER = 'user-push-test';

interface FakeSubscription {
  endpoint: string;
  options: { applicationServerKey: ArrayBuffer };
  toJSON: () => { endpoint: string; keys: { p256dh: string; auth: string } };
  unsubscribe: ReturnType<typeof vi.fn>;
}

function fakeSubscription(key: string, endpoint = 'https://push.example.test/send/abc'): FakeSubscription {
  return {
    endpoint,
    options: { applicationServerKey: urlBase64ToUint8Array(key).buffer },
    toJSON: () => ({ endpoint, keys: { p256dh: 'p256dh-tong-hop', auth: 'auth-tong-hop' } }),
    unsubscribe: vi.fn(async () => true),
  };
}

/** Service worker + PushManager giả: `current` là đăng ký hiện có của trình duyệt. */
function stubPushApi(current: FakeSubscription | null) {
  const state = { current };
  const pushManager = {
    getSubscription: vi.fn(async () => state.current),
    subscribe: vi.fn(async ({ applicationServerKey }: { userVisibleOnly: boolean; applicationServerKey: Uint8Array }) => {
      state.current = fakeSubscription(btoa(String.fromCharCode(...applicationServerKey)), 'https://push.example.test/send/new');
      return state.current;
    }),
  };
  const registration = { pushManager };
  const serviceWorker = {
    register: vi.fn(async () => registration),
    ready: Promise.resolve(registration),
    getRegistration: vi.fn(async () => registration),
  };
  vi.stubGlobal('navigator', { ...navigator, serviceWorker, userAgent: 'Mozilla/5.0 (Windows NT 10.0) Chrome/130.0' });
  vi.stubGlobal('PushManager', class {});
  vi.stubGlobal('Notification', class { static permission = 'granted'; });
  return { state, pushManager, serviceWorker };
}

function devicesStub() {
  return stubFetch((url, init) => {
    if (url.endsWith('/api/v1/push/subscriptions') && init?.method === 'POST') {
      return jsonResponse({ subscription_id: 'psub_moi', label: 'Chrome · Windows', created_at: '2026-10-22T06:00:00Z',
        last_sent_at: null, last_error: null }, 201);
    }
    if (url.includes('/api/v1/push/subscriptions/psub_moi') && init?.method === 'DELETE') return new Response(null, { status: 204 });
    if (url.includes('/api/v1/push/subscriptions/psub_cu') && init?.method === 'DELETE') return errorResponse(404, 'not_found', 'Không có');
    return undefined;
  });
}

beforeEach(() => { window.localStorage.clear(); });
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe('web push của thiết bị này (Spec 168 §4)', () => {
  it('khóa base64url thành byte; nhãn thiết bị chỉ gồm trình duyệt và hệ điều hành', () => {
    expect(urlBase64ToUint8Array(PUBLIC_KEY)).toHaveLength(65);
    expect(urlBase64ToUint8Array('AQID')).toEqual(new Uint8Array([1, 2, 3]));
    expect(deviceLabel('Mozilla/5.0 (Windows NT 10.0; Win64) AppleWebKit Chrome/130.0 Safari/537.36 Edg/130.0')).toBe('Edge · Windows');
    expect(deviceLabel('Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit Version/17.0 Mobile Safari/604.1')).toBe('Safari · iOS');
    expect(deviceLabel('Mozilla/5.0 (Linux; Android 14) AppleWebKit Chrome/130.0 Mobile Safari/537.36')).toBe('Chrome · Android');
  });

  it('jsdom không có PushManager: không hỗ trợ', () => {
    expect(pushSupport()).toBe('unsupported');
  });

  it('đăng ký mới: subscribe bằng khóa của server, gửi endpoint + khóa thiết bị, nhớ id và báo danh sách đổi', async () => {
    const api = stubPushApi(null);
    const stub = devicesStub();
    const changed = vi.fn();
    window.addEventListener(PUSH_DEVICES_CHANGED, changed);
    expect(pushSupport()).toBe('supported');
    await expect(enablePushOnThisDevice(PUBLIC_KEY, { devUser: USER })).resolves.toBe('psub_moi');
    const options = api.pushManager.subscribe.mock.calls[0][0];
    expect(options.userVisibleOnly).toBe(true);
    expect(Array.from(options.applicationServerKey)).toEqual(Array.from(urlBase64ToUint8Array(PUBLIC_KEY)));
    const [post] = stub.callsTo('/api/v1/push/subscriptions');
    expect(post.body).toEqual({ endpoint: 'https://push.example.test/send/new',
      keys: { p256dh: 'p256dh-tong-hop', auth: 'auth-tong-hop' }, label: 'Chrome · Windows' });
    expect(thisDeviceSubscriptionId(USER)).toBe('psub_moi');
    expect(changed).toHaveBeenCalled();
    window.removeEventListener(PUSH_DEVICES_CHANGED, changed);
  });

  it('đăng ký cũ cùng khóa thì dùng lại; khóa server đã đổi thì hủy rồi đăng ký lại', async () => {
    const same = fakeSubscription(PUBLIC_KEY);
    let api = stubPushApi(same);
    devicesStub();
    await enablePushOnThisDevice(PUBLIC_KEY, { devUser: USER });
    expect(api.pushManager.subscribe).not.toHaveBeenCalled();
    expect(same.unsubscribe).not.toHaveBeenCalled();

    vi.unstubAllGlobals();
    const stale = fakeSubscription(OTHER_KEY);
    api = stubPushApi(stale);
    devicesStub();
    await enablePushOnThisDevice(PUBLIC_KEY, { devUser: USER });
    expect(stale.unsubscribe).toHaveBeenCalled();
    expect(api.pushManager.subscribe).toHaveBeenCalledTimes(1);
  });

  it('gỡ thiết bị này: xóa ở server, hủy đăng ký trình duyệt, không tự đăng ký lại; đăng xuất thì không đánh dấu từ chối', async () => {
    const api = stubPushApi(null);
    devicesStub();
    await enablePushOnThisDevice(PUBLIC_KEY, { devUser: USER });
    const subscription = api.state.current!;
    await removePushDevice('psub_moi', { devUser: USER });
    expect(subscription.unsubscribe).toHaveBeenCalled();
    expect(thisDeviceSubscriptionId(USER)).toBeNull();
    expect(pushDeclinedOnThisDevice(USER)).toBe(true);

    await enablePushOnThisDevice(PUBLIC_KEY, { devUser: USER });
    expect(pushDeclinedOnThisDevice(USER)).toBe(false);
    await forgetPushOnLogout({ devUser: USER });
    expect(thisDeviceSubscriptionId(USER)).toBeNull();
    expect(pushDeclinedOnThisDevice(USER)).toBe(false);
  });

  it('thiết bị khác đã không còn ở server (404): coi như đã gỡ; lỗi khác thì báo', async () => {
    stubPushApi(null);
    devicesStub();
    await expect(removePushDevice('psub_cu', { devUser: USER })).resolves.toBeUndefined();
    stubFetch(() => errorResponse(503, 'unavailable', 'Tạm lỗi'));
    await expect(removePushDevice('psub_khac', { devUser: USER })).rejects.toMatchObject({ status: 503 });
  });
});
