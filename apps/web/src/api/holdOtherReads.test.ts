import { afterEach, describe, expect, it, vi } from 'vitest';
import { createConversation, getUserPreferences, holdOtherReads, listConversations } from './client';
import { jsonResponse, stubFetch } from '../test/apiStub';

const OPTIONS = { devUser: 'user-sample-manager' };

function stubAll() {
  return stubFetch((url, init) => {
    if (init?.method === 'POST') return jsonResponse({ conversation_id: 'conv-1' }, 201);
    if (url.includes('/me/preferences')) return jsonResponse({ approval_mode: 'ask' });
    if (url.includes('/conversations')) return jsonResponse({ items: [], next_cursor: null });
    return undefined;
  });
}

// Spec 140 D16 (E5): mở thẳng một hội thoại thì nội dung hội thoại đọc trước, các GET khác lúc vào app chờ.
describe('holdOtherReads', () => {
  afterEach(() => { vi.useRealTimers(); });

  it('GET khác chờ lượt đọc trước xong; GET `first` và mutation đi ngay', async () => {
    const stub = stubAll();
    let finish = () => {};
    holdOtherReads(new Promise<void>((resolve) => { finish = resolve; }));
    const preferences = getUserPreferences(OPTIONS);
    await listConversations({ ...OPTIONS, first: true });
    await createConversation('sample-orchestrator', OPTIONS);
    expect(stub.callsTo('/me/preferences')).toHaveLength(0);
    finish();
    await preferences;
    expect(stub.callsTo('/me/preferences')).toHaveLength(1);
    // Hết giữ: GET sau đó đi ngay.
    await getUserPreferences(OPTIONS);
    expect(stub.callsTo('/me/preferences')).toHaveLength(2);
  });

  it('lượt đọc trước lỗi cũng thả các GET khác', async () => {
    const stub = stubAll();
    let fail = () => {};
    holdOtherReads(new Promise<void>((_, reject) => { fail = () => reject(new Error('mạng lỗi')); }));
    const preferences = getUserPreferences(OPTIONS);
    fail();
    await preferences;
    expect(stub.callsTo('/me/preferences')).toHaveLength(1);
  });

  it('giữ lại cùng một lượt đọc (lúc tải trang rồi lúc App chọn org): hạn 2,5 s tính từ lần đầu', async () => {
    vi.useFakeTimers();
    const stub = stubAll();
    const until = new Promise<void>(() => {});
    holdOtherReads(until);
    await vi.advanceTimersByTimeAsync(2_000);
    holdOtherReads(until);
    const preferences = getUserPreferences(OPTIONS);
    await vi.advanceTimersByTimeAsync(600);
    await preferences;
    expect(stub.callsTo('/me/preferences')).toHaveLength(1);
  });

  it('lượt đọc trước treo: GET khác chờ tối đa 2,5 s', async () => {
    vi.useFakeTimers();
    const stub = stubAll();
    holdOtherReads(new Promise<void>(() => {}));
    const preferences = getUserPreferences(OPTIONS);
    await vi.advanceTimersByTimeAsync(2_400);
    expect(stub.callsTo('/me/preferences')).toHaveLength(0);
    await vi.advanceTimersByTimeAsync(200);
    await preferences;
    expect(stub.callsTo('/me/preferences')).toHaveLength(1);
  });
});
