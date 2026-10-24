import { act, renderHook, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError, listTasksPage } from './client';
import { useTaskList } from './useTaskList';

vi.mock('./client', async (importOriginal) => ({ ...(await importOriginal<typeof import('./client')>()), listTasksPage: vi.fn() }));
const listPage = vi.mocked(listTasksPage);

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
}

const failure = () => new ApiError(500, { code: 'internal_error', message: 'boom', correlation_id: 'req-1', retryable: true });

describe('useTaskList', () => {
  beforeEach(() => { listPage.mockReset(); });

  it('đọc lại ngầm sau lỗi (revision đổi) giữ lỗi tới khi có kết quả, không bật loading', async () => {
    listPage.mockRejectedValueOnce(failure());
    const { result, rerender } = renderHook(({ rev }) => useTaskList('u', [rev]), { initialProps: { rev: 0 } });
    await waitFor(() => expect(result.current.error?.correlationId).toBe('req-1'));
    const next = deferred<{ items: []; next_cursor: null }>();
    listPage.mockReturnValueOnce(next.promise as never);
    rerender({ rev: 1 });
    expect(result.current).toMatchObject({ loading: false });
    expect(result.current.error?.correlationId).toBe('req-1');
    await act(async () => next.resolve({ items: [], next_cursor: null }));
    expect(result.current).toMatchObject({ error: null, loading: false });
  });

  it('bấm Thử lại thì xóa lỗi và hiện đang tải', async () => {
    listPage.mockRejectedValueOnce(failure());
    const { result } = renderHook(() => useTaskList('u', [0]));
    await waitFor(() => expect(result.current.error).not.toBeNull());
    listPage.mockReturnValueOnce(new Promise(() => {}) as never);
    act(() => result.current.reload());
    expect(result.current).toMatchObject({ error: null, loading: true });
  });
});
