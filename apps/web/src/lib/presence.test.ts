import { renderHook } from '@testing-library/react';
import { StrictMode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { stubFetch } from '../test/apiStub';
import { AWAY_GRACE_MS, HEARTBEAT_MS, presenceDeviceId, usePresence } from './presence';

let focused = true;
let visibility: DocumentVisibilityState = 'visible';

beforeEach(() => {
  vi.useFakeTimers();
  focused = true;
  visibility = 'visible';
  vi.spyOn(document, 'hasFocus').mockImplementation(() => focused);
  vi.spyOn(document, 'visibilityState', 'get').mockImplementation(() => visibility);
  window.localStorage.clear();
});
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

function presenceStub() {
  const stub = stubFetch((url) => (url.endsWith('/api/v1/presence') ? new Response(null, { status: 204 }) : undefined));
  const sent = () => stub.callsTo('/api/v1/presence').map((call) => (call.body as { active: boolean }).active);
  return { stub, sent };
}

describe('hiện diện của tab (Spec 168 §2)', () => {
  it('id thiết bị ngẫu nhiên, giữ trong trình duyệt', () => {
    const id = presenceDeviceId();
    expect(id).toMatch(/^[0-9a-f]{32}$/);
    expect(presenceDeviceId()).toBe(id);
  });

  it('đang xem: báo ngay rồi mỗi phút; quay lại tab liên tục không gửi dày', async () => {
    const { stub, sent } = presenceStub();
    renderHook(() => usePresence('user-a'));
    expect(sent()).toEqual([true]);
    const body = stub.callsTo('/api/v1/presence')[0].body as { device_id: string };
    expect(body.device_id).toBe(presenceDeviceId());
    window.dispatchEvent(new Event('focus'));
    expect(sent()).toEqual([true]);
    await vi.advanceTimersByTimeAsync(HEARTBEAT_MS);
    expect(sent()).toEqual([true, true]);
  });

  it('rời tab quá 15 giây thì báo đã rời (keepalive); quay lại sớm thì không', async () => {
    const { stub, sent } = presenceStub();
    renderHook(() => usePresence('user-a'));
    focused = false;
    window.dispatchEvent(new Event('blur'));
    await vi.advanceTimersByTimeAsync(AWAY_GRACE_MS - 1000);
    focused = true;
    window.dispatchEvent(new Event('focus'));
    await vi.advanceTimersByTimeAsync(AWAY_GRACE_MS);
    expect(sent()).toEqual([true]);

    visibility = 'hidden';
    document.dispatchEvent(new Event('visibilitychange'));
    await vi.advanceTimersByTimeAsync(AWAY_GRACE_MS);
    expect(sent()).toEqual([true, false]);
    const last = stub.mock.mock.calls.at(-1)?.[1] as RequestInit;
    expect(last.keepalive).toBe(true);
  });

  it('StrictMode gắn hook hai lần: lần báo hiện diện sau đợi lần báo rời trước đó có trả lời', async () => {
    const sent: boolean[] = [];
    let answerLeave: (() => void) | undefined;
    vi.stubGlobal('fetch', vi.fn((_url: string, init?: RequestInit) => {
      const { active } = JSON.parse(String(init?.body)) as { active: boolean };
      sent.push(active);
      const answered = new Response(null, { status: 204 });
      return active ? Promise.resolve(answered) : new Promise<Response>((done) => { answerLeave = () => done(answered); });
    }));
    renderHook(() => usePresence('user-a'), { wrapper: StrictMode });
    await vi.advanceTimersByTimeAsync(0);
    expect(sent).toEqual([true, false]);
    answerLeave?.();
    await vi.advanceTimersByTimeAsync(0);
    expect(sent).toEqual([true, false, true]);
  });

  it('đóng trang hoặc unmount: báo đã rời một lần', () => {
    const { sent } = presenceStub();
    const { unmount } = renderHook(() => usePresence('user-a'));
    window.dispatchEvent(new Event('pagehide'));
    unmount();
    expect(sent()).toEqual([true, false]);
  });
});
