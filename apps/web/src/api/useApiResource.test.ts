import { act, renderHook, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { useApiResource } from './useApiResource';

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
}

describe('useApiResource', () => {
  it('không có cacheKey: bật loading mỗi lần đọc lại (hành vi cũ)', async () => {
    const loader = vi.fn().mockResolvedValue('a');
    const { result, rerender } = renderHook(({ rev }) => useApiResource(loader, [rev]), { initialProps: { rev: 0 } });
    await waitFor(() => expect(result.current.data).toBe('a'));
    const next = deferred<string>();
    loader.mockReturnValueOnce(next.promise);
    rerender({ rev: 1 });
    expect(result.current.loading).toBe(true);
    await act(async () => next.resolve('b'));
    expect(result.current).toMatchObject({ data: 'b', loading: false });
  });

  it('có cacheKey: đọc lại ngầm khi revision đổi, giữ dữ liệu và không bật loading', async () => {
    const loader = vi.fn().mockResolvedValue('a');
    const { result, rerender } = renderHook(
      ({ rev }) => useApiResource(loader, [rev], undefined, 'k'), { initialProps: { rev: 0 } }
    );
    expect(result.current.loading).toBe(true);
    await waitFor(() => expect(result.current.data).toBe('a'));
    const next = deferred<string>();
    loader.mockReturnValueOnce(next.promise);
    rerender({ rev: 1 });
    expect(result.current).toMatchObject({ data: 'a', loading: false });
    await act(async () => next.resolve('b'));
    expect(result.current.data).toBe('b');
  });

  it('mount lại (đổi trang rồi quay lại) hiện ngay bản đệm của cùng key', async () => {
    const first = renderHook(() => useApiResource(() => Promise.resolve('a'), [], undefined, 'page'));
    await waitFor(() => expect(first.result.current.data).toBe('a'));
    first.unmount();

    const pending = deferred<string>();
    const second = renderHook(() => useApiResource(() => pending.promise, [], undefined, 'page'));
    expect(second.result.current).toMatchObject({ data: 'a', loading: false, error: null });
    await act(async () => pending.resolve('b'));
    expect(second.result.current.data).toBe('b');
  });

  it('đổi sang key chưa có bản đệm: không lộ dữ liệu của key cũ, báo loading', async () => {
    const loader = vi.fn((key: string) => Promise.resolve(`data-${key}`));
    const { result, rerender } = renderHook(
      ({ id }) => useApiResource(() => loader(id), [id], undefined, `item:${id}`), { initialProps: { id: '1' } }
    );
    await waitFor(() => expect(result.current.data).toBe('data-1'));
    rerender({ id: '2' });
    expect(result.current).toMatchObject({ data: null, loading: true });
    await waitFor(() => expect(result.current.data).toBe('data-2'));
    // Quay lại key cũ: có bản đệm nên hiện ngay.
    rerender({ id: '1' });
    expect(result.current).toMatchObject({ data: 'data-1', loading: false });
  });

  it('lỗi thì bỏ bản đệm: lần mount sau không hiện lại dữ liệu cũ', async () => {
    const first = renderHook(() => useApiResource(() => Promise.resolve('a'), [], undefined, 'gone'));
    await waitFor(() => expect(first.result.current.data).toBe('a'));
    first.unmount();

    const failing = renderHook(() => useApiResource(() => Promise.reject(new Error('403')), [], undefined, 'gone'));
    await waitFor(() => expect(failing.result.current.error).not.toBeNull());
    expect(failing.result.current.data).toBeNull();
    failing.unmount();

    const third = renderHook(() => useApiResource(() => new Promise<string>(() => {}), [], undefined, 'gone'));
    expect(third.result.current).toMatchObject({ data: null, loading: true });
  });

  it('đọc lại trả dữ liệu giống hệt thì giữ nguyên reference (không render lại phía dưới)', async () => {
    const loader = vi.fn().mockImplementation(() => Promise.resolve({ items: [{ id: 'x', n: 1 }] }));
    const { result, rerender } = renderHook(
      ({ rev }) => useApiResource(loader, [rev], undefined, 'same-ref'), { initialProps: { rev: 0 } }
    );
    await waitFor(() => expect(result.current.data).not.toBeNull());
    const first = result.current.data;
    rerender({ rev: 1 });
    await waitFor(() => expect(loader).toHaveBeenCalledTimes(2));
    await act(async () => { await Promise.resolve(); });
    expect(result.current.data).toBe(first);
    loader.mockImplementation(() => Promise.resolve({ items: [{ id: 'x', n: 2 }] }));
    rerender({ rev: 2 });
    await waitFor(() => expect(result.current.data).not.toBe(first));
    expect(result.current.data).toEqual({ items: [{ id: 'x', n: 2 }] });
  });
});
