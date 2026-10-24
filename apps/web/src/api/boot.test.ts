import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { setCurrentOrg, setSessionAuth } from './client';
import { startBoot, takeBootAuth, takeBootMemberships } from './boot';
import { clearConversationPrefetch } from './useConversation';
import { jsonResponse, stubFetch } from '../test/apiStub';
import { SESSION_STORAGE_KEY } from '../auth/session';
import { ORG_STORAGE_KEY } from '../auth/orgSelection';

const USER = 'user-sample-manager';

function stubBoot() {
  return stubFetch((url) => {
    if (url.includes('/auth/memberships')) return jsonResponse({ items: [{ org_id: 'org-root' }, { org_id: 'org-space' }] });
    if (url.includes('/auth/me')) return jsonResponse({ principal_id: USER, auth_method: 'dev' });
    if (url.includes('/requests') || url.includes('/threads') || url.includes('/messages')) {
      return jsonResponse({ items: [], next_cursor: null });
    }
    return undefined;
  });
}

const settle = () => new Promise((resolve) => { setTimeout(resolve, 0); });

// Spec 140 D16 (E5): lúc tải trang hỏi phiên, org và nội dung hội thoại mở thẳng ngay, `App` dùng lại kết quả một lần.
describe('startBoot', () => {
  beforeEach(() => {
    clearConversationPrefetch();
    window.sessionStorage.setItem(SESSION_STORAGE_KEY, USER);
  });
  afterEach(() => {
    window.sessionStorage.clear();
    setCurrentOrg(null);
    setSessionAuth('dev');
    takeBootAuth();
    takeBootMemberships(USER);
  });

  it('mở thẳng hội thoại: đọc nội dung với org nhớ trong phiên, trước khi App chọn org', async () => {
    window.sessionStorage.setItem(ORG_STORAGE_KEY, JSON.stringify({ user: USER, org: 'org-space' }));
    const stub = stubBoot();
    startBoot('/conversations/conv-1');
    await settle();
    await settle();
    const [requests] = stub.callsTo('/conversations/conv-1/requests');
    expect(requests.headers['X-CAI-Org']).toBe('org-space');
    expect(requests.headers['X-Dev-User']).toBe(USER);
    // App chưa đổi org đang chọn: các request khác vẫn theo org đang chọn.
    expect(stub.callsTo('/auth/memberships')[0].headers['X-CAI-Org']).toBeUndefined();
  });

  it('App lấy lại /auth/me và /auth/memberships đúng một lần, chỉ cho đúng người', async () => {
    const stub = stubBoot();
    startBoot('/workspace');
    const auth = takeBootAuth();
    expect(auth).not.toBeNull();
    expect(takeBootAuth()).toBeNull();
    await expect(auth).resolves.toMatchObject({ principal_id: USER });
    await settle();
    expect(takeBootMemberships('user-other')).toBeNull();
    startBoot('/workspace');
    await settle();
    await settle();
    await expect(takeBootMemberships(USER)).resolves.toMatchObject({ items: [{ org_id: 'org-root' }, { org_id: 'org-space' }] });
    expect(takeBootMemberships(USER)).toBeNull();
    // Không mở hội thoại: không đọc trước gì.
    expect(stub.callsTo('/requests')).toHaveLength(0);
  });

  it('org nhớ trong phiên không còn: không đọc trước (App sẽ về trang chủ)', async () => {
    window.sessionStorage.setItem(ORG_STORAGE_KEY, JSON.stringify({ user: USER, org: 'org-gone' }));
    const stub = stubBoot();
    startBoot('/conversations/conv-1');
    await settle();
    await settle();
    expect(stub.callsTo('/auth/memberships')).toHaveLength(1);
    expect(stub.callsTo('/requests')).toHaveLength(0);
  });
});
