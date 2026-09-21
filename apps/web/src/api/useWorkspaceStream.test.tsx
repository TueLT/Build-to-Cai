import { act, renderHook, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { readFrames, useWorkspaceStream, type StreamFrame } from './useWorkspaceStream';
vi.mock('./runtimeConfig', () => ({ runtimeConfig: { streamReconnectBaseMs: 5, streamReconnectMaxMs: 1000, streamReconnectAttempts: 3, streamIdleTimeoutMs: 5000 } }));
const encoder = new TextEncoder();
function channel() {
  let controller!: ReadableStreamDefaultController<Uint8Array>;
  const response = new Response(new ReadableStream<Uint8Array>({ start(value) { controller = value; } }), { headers: { 'Content-Type': 'text/event-stream' } });
  return { response, send: (text: string) => controller.enqueue(encoder.encode(text)), close: () => controller.close() };
}
const ready = (cursor: string) => `event: ready\ndata: {"frame_type":"ready","cursor":"${cursor}"}\n\n`;
const event = (id: string) => `event: message.created\nid: ${id}\ndata: {"text":"untrusted event payload"}\n\n`;

describe('Stream theo identity', () => {
  it('parser giữ frame/UTF-8 qua chunk, bỏ heartbeat và nối data nhiều dòng', async () => {
    const frames: StreamFrame[] = [];
    const input = encoder.encode(': heartbeat\r\n\r\nevent: ready\r\nid: c1\r\ndata: Tiếng Việt\r\ndata: dòng 2\r\n\r\n');
    const body = new ReadableStream<Uint8Array>({ start(controller) { for (const byte of input) controller.enqueue(new Uint8Array([byte])); controller.close(); } });
    await readFrames(body, frame => frames.push(frame), new AbortController().signal);
    expect(frames).toEqual([{ event: 'ready', id: 'c1', data: 'Tiếng Việt\ndòng 2' }]);
  });
  it('ready invalidates bootstrap, reconnect gửi cursor, event trùng không cập nhật lần nữa', async () => {
    const first = channel(); const second = channel();
    const fetch = vi.fn().mockResolvedValueOnce(first.response).mockResolvedValueOnce(second.response);
    vi.stubGlobal('fetch', fetch);
    const { result, unmount } = renderHook(() => useWorkspaceStream('user-a'));
    await act(async () => first.send(ready('head')));
    await waitFor(() => expect(result.current.revision).toBe(1));
    await act(async () => first.send(event('c1')));
    await waitFor(() => expect(result.current.revision).toBe(2));
    await act(async () => first.send(event('c1')));
    await new Promise(resolve => setTimeout(resolve, 10));
    expect(result.current.revision).toBe(2);
    await act(async () => first.close());
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
    expect(fetch.mock.calls[1][1].headers['Last-Event-ID']).toBe('c1');
    expect(fetch.mock.calls[1][1].headers['X-Dev-User']).toBe('user-a');
    await act(async () => second.send('event: reset_required\ndata: {}\n\n' + ready('new-head')));
    await waitFor(() => expect(result.current.status).toBe('live'));
    await waitFor(() => expect(result.current.revision).toBeGreaterThan(2));
    unmount();
  });
  it('đổi identity hủy stream cũ và không mang cursor sang người mới', async () => {
    const first = channel(); const second = channel();
    const fetch = vi.fn().mockResolvedValueOnce(first.response).mockResolvedValueOnce(second.response); vi.stubGlobal('fetch', fetch);
    const { result, rerender, unmount } = renderHook(({ user }) => useWorkspaceStream(user), { initialProps: { user: 'a' } });
    await act(async () => first.send(ready('private-cursor')));
    await waitFor(() => expect(result.current.status).toBe('live'));
    rerender({ user: 'b' });
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
    expect(fetch.mock.calls[0][1].signal.aborted).toBe(true);
    expect(fetch.mock.calls[1][1].headers['Last-Event-ID']).toBeUndefined();
    expect(fetch.mock.calls[1][1].headers['X-Dev-User']).toBe('b');
    unmount();
  });
  it('503 bật fallback rõ ràng; 403 dừng thay vì polling bypass', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(new Response('', { status: 503 })).mockResolvedValueOnce(new Response('', { status: 403 })));
    const { result, rerender } = renderHook(({ user }) => useWorkspaceStream(user), { initialProps: { user: 'a' } });
    await waitFor(() => expect(result.current.status).toBe('fallback'));
    rerender({ user: 'b' });
    await waitFor(() => expect(result.current.status).toBe('denied'));
  });
  it('transport lỗi chỉ retry đến giới hạn rồi fallback', async () => {
    const fetch = vi.fn().mockRejectedValue(new Error('offline')); vi.stubGlobal('fetch', fetch);
    const { result } = renderHook(() => useWorkspaceStream('a'));
    await waitFor(() => expect(result.current.status).toBe('fallback'));
    expect(fetch).toHaveBeenCalledTimes(3);
  });
});
