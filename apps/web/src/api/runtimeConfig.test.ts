import { describe, expect, it, vi } from 'vitest';
import { runtimeConfig } from './runtimeConfig';
import { listRequests } from './client';

describe('config và pagination', () => {
  it('nhịp reconnect và polling là hằng số hợp lệ (Spec 177 §2)', () => {
    for (const value of Object.values(runtimeConfig)) {
      expect(Number.isSafeInteger(value) && value > 0).toBe(true);
    }
    expect(runtimeConfig.streamReconnectBaseMs).toBeLessThan(runtimeConfig.streamReconnectMaxMs);
  });

  it('không mất run nằm ở trang requests sau', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch');
    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ items: [{ request_id: 'r1' }], next_cursor: 'next' })));
    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ items: [{ request_id: 'r2' }], next_cursor: null })));
    const page = await listRequests('c1', { devUser: 'u1' });
    expect(page.items.map((item) => item.request_id)).toEqual(['r1', 'r2']);
    expect(fetchMock.mock.calls[1][0]).toContain('cursor=next');
  });

  it('cursor lặp không gây vòng tải vô hạn', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () => new Response(JSON.stringify({ items: [], next_cursor: 'same' })));
    await expect(listRequests('c1', { devUser: 'u1' })).rejects.toThrow('cursor lặp');
  });
});
