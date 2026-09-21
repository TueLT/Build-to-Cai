import { act, renderHook, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { useApiResource } from './useApiResource';

describe('Tự cập nhật notification/task', () => {
  it('xóa lỗi cũ khi lần tự cập nhật sau thành công', async () => {
    const loader = vi.fn().mockRejectedValueOnce(new Error('offline')).mockResolvedValue(['approval']);
    const { result } = renderHook(() => useApiResource(loader, [], 100));
    await waitFor(() => expect(result.current.error).not.toBeNull());
    await waitFor(() => expect(result.current.data).toEqual(['approval']));
    expect(result.current.error).toBeNull();
  });

  it('không chồng request chậm; cập nhật sau khi hoàn tất và dừng khi unmount', async () => {
    let resolve!: (value: string[]) => void;
    const loader = vi.fn(() => new Promise<string[]>(done => { resolve = done; }));
    const { result, unmount } = renderHook(() => useApiResource(loader, [], 15));
    await new Promise(done => setTimeout(done, 40));
    expect(loader).toHaveBeenCalledTimes(1);
    await act(async () => resolve(['approval-1']));
    await waitFor(() => expect(loader).toHaveBeenCalledTimes(2));
    expect(result.current.data).toEqual(['approval-1']);
    unmount();
    await act(async () => resolve(['approval-2']));
    await new Promise(done => setTimeout(done, 40));
    expect(loader).toHaveBeenCalledTimes(2);
  });

  it('response cũ không ghi đè dữ liệu khi đổi người dùng', async () => {
    let resolveOld!: (value: string[]) => void;
    const { result, rerender } = renderHook(({ user }) => useApiResource(
      () => user === 'ops' ? new Promise<string[]>(done => { resolveOld = done; }) : Promise.resolve(['hr-task']),
      [user], 1000), { initialProps: { user: 'ops' } });
    rerender({ user: 'hr' });
    await waitFor(() => expect(result.current.data).toEqual(['hr-task']));
    await act(async () => resolveOld(['ops-approval']));
    expect(result.current.data).toEqual(['hr-task']);
  });
});
