import { describe, expect, it, vi } from 'vitest';
import { positiveInteger } from './runtimeConfig';
import { listRequests } from './client';

describe('config và pagination', () => {
  it('đọc override, từ chối giá trị gây polling loop', () => {
    expect(positiveInteger('poll', undefined, 3000)).toBe(3000);
    expect(positiveInteger('poll', '1000', 3000)).toBe(1000);
    for (const value of ['0', '-1', '', 'NaN', 'Infinity', '1.5']) {
      expect(() => positiveInteger('poll', value, 3000)).toThrow();
    }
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
