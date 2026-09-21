import { act, renderHook, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { useTaskList } from './useTaskList';
import { errorResponse, jsonResponse, stubFetch } from '../test/apiStub';

function task(id: string) {
  return {
    task_id: id,
    objective: `Mục tiêu ${id}`,
    status: 'open',
    requester_ref: 'user-van-hanh',
    assignee_ref: 'user-nhan-luc',
    version: 0,
  };
}

const PAGE_ONE = { items: [task('t1'), task('t2')], next_cursor: 'cursor-2' };
const PAGE_TWO = { items: [task('t3')], next_cursor: null };

describe('useTaskList', () => {
  it('tải trang đầu; "Tải thêm" đi theo next_cursor và nối vào danh sách', async () => {
    const stub = stubFetch((url) => {
      if (!url.includes('/api/v1/tasks')) return undefined;
      if (url.includes('cursor=cursor-2')) return jsonResponse(PAGE_TWO);
      return jsonResponse(PAGE_ONE);
    });
    const { result } = renderHook(() => useTaskList('user-van-hanh', [0]));

    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.tasks.map((task) => task.task_id)).toEqual(['t1', 't2']);
    expect(result.current.hasMore).toBe(true);
    expect(stub.callsTo('/api/v1/tasks')).toHaveLength(1);

    act(() => result.current.loadMore());

    await waitFor(() => expect(result.current.loadingMore).toBe(false));
    expect(result.current.tasks.map((task) => task.task_id)).toEqual(['t1', 't2', 't3']);
    expect(result.current.hasMore).toBe(false);
    const second = stub.callsTo('/api/v1/tasks')[1];
    expect(second.url).toContain('cursor=cursor-2');
    expect(second.headers['X-Dev-User']).toBe('user-van-hanh');
  });

  it('revision đổi thì tải lại trang đầu, bỏ cursor và trang đã nối', async () => {
    let revision = 0;
    stubFetch((url) => {
      if (!url.includes('/api/v1/tasks')) return undefined;
      if (url.includes('cursor=')) return jsonResponse(PAGE_TWO);
      revision += 1;
      return jsonResponse({ ...PAGE_ONE, items: [task(`t1-r${revision}`)] });
    });
    const { result, rerender } = renderHook(({ rev }) => useTaskList('user-van-hanh', [rev]), {
      initialProps: { rev: 0 },
    });

    await waitFor(() => expect(result.current.loading).toBe(false));
    act(() => result.current.loadMore());
    await waitFor(() => expect(result.current.tasks.map((task) => task.task_id)).toEqual(['t1-r1', 't3']));

    rerender({ rev: 1 });
    await waitFor(() => expect(result.current.tasks.map((task) => task.task_id)).toEqual(['t1-r2']));
    expect(result.current.hasMore).toBe(true);
    expect(result.current.loadingMore).toBe(false);
  });

  it('lỗi API thì báo lỗi, không còn dữ liệu cũ và không có trang kế', async () => {
    stubFetch((url) => (url.includes('/api/v1/tasks') ? errorResponse(503, 'dependency_unavailable', 'DB chưa cấu hình') : undefined));
    const { result } = renderHook(() => useTaskList('user-van-hanh', [0]));

    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.error?.status).toBe(503);
    expect(result.current.tasks).toEqual([]);
    expect(result.current.hasMore).toBe(false);
  });
});
