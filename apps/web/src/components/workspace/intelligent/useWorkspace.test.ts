import { act, renderHook, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { WorkspaceLayoutItem, WorkspaceView } from '../../../api/client';
import { errorResponse, jsonResponse, stubFetch } from '../../../test/apiStub';
import { useWorkspace } from './useWorkspace';

/** Workspace lưu ở server (Spec 068): đọc qua API, bố cục lưu lạc quan + quay lại khi lỗi, gộp khi 409, state debounce. */

const cell = (ref: string, x: number, y: number, w: number, h: number): WorkspaceLayoutItem => ({ ref, x, y, w, h });

const BASE: WorkspaceLayoutItem[] = [
  cell('platform:action', 0, 0, 6, 6), cell('platform:overview', 6, 0, 6, 6), cell('platform:agents', 0, 6, 12, 9),
];

function view(overrides: Partial<WorkspaceView> = {}): WorkspaceView {
  return {
    layout: { items: BASE, version: 1 },
    artifacts: [{
      ref: 'user:wg_1', artifact_id: 'wg_1', title: 'Việc cần làm', version: 1, revision: '1', html_sha256: 'a'.repeat(64),
      size_bytes: 10, archived: false, created_at: '2026-10-13T01:00:00Z', updated_at: '2026-10-13T01:00:00Z',
      source: { kind: 'artifact_render', file_id: 'cf_1', conversation_id: 'conv_1', run_id: 'run_1', agent_id: 'lead', prompt: null },
    }],
    template_artifacts: [],
    states: { 'user:wg_1': { state: { done: [true] }, version: 2, artifact_version: '1' } },
    ...overrides,
  };
}

const conflict = (current: unknown) => jsonResponse(
  { code: 'version_conflict', message: 'đã sửa ở nơi khác', correlation_id: 'c', retryable: false, current }, 409);

beforeEach(() => {
  vi.useRealTimers();
});

describe('useWorkspace', () => {
  it('đọc workspace từ API (không dùng localStorage)', async () => {
    const setItem = vi.spyOn(Storage.prototype, 'setItem');
    stubFetch((url) => (url.endsWith('/api/v1/me/workspace') ? jsonResponse(view()) : undefined));
    const { result } = renderHook(() => useWorkspace('user-a'));
    await waitFor(() => expect(result.current.layout).toEqual(BASE));
    expect(result.current.artifacts.map((artifact) => artifact.ref)).toEqual(['user:wg_1']);
    expect(result.current.states['user:wg_1'].state).toEqual({ done: [true] });
    expect(setItem).not.toHaveBeenCalled();
  });

  it('đổi bố cục: UI đổi ngay rồi lưu; API lỗi thì quay về bản server và báo', async () => {
    let fail = false;
    const stub = stubFetch((url, init) => {
      if (url.endsWith('/me/workspace')) return jsonResponse(view());
      if (url.endsWith('/me/workspace/layout') && init?.method === 'PUT') {
        if (fail) return errorResponse(503, 'dependency_unavailable', 'DB tạm lỗi');
        const body = JSON.parse(String(init.body));
        return jsonResponse({ items: body.items, version: body.expected_version + 1 });
      }
      return undefined;
    });
    const { result } = renderHook(() => useWorkspace('user-a'));
    await waitFor(() => expect(result.current.layout).toEqual(BASE));
    act(() => result.current.changeLayout((items) => items.map((entry) => ({ ...entry, w: 4 }))));
    expect(result.current.layout.every((entry) => entry.w === 4)).toBe(true);
    await waitFor(() => expect(stub.callsTo('/me/workspace/layout')).toHaveLength(1));
    expect(stub.callsTo('/me/workspace/layout')[0].body).toMatchObject({ expected_version: 1 });
    await waitFor(() => expect(result.current.saveError).toBeNull());

    fail = true;
    act(() => result.current.changeLayout((items) => items.slice(1)));
    expect(result.current.layout).toHaveLength(2);
    await waitFor(() => expect(result.current.saveError?.status).toBe(503));
    expect(result.current.layout.map((entry) => entry.w)).toEqual([4, 4, 4]); // bản server lần lưu trước
  });

  it('đọc bố cục từ server thì dồn lên (lấp chỗ trống phía trên)', async () => {
    stubFetch((url) => (url.endsWith('/api/v1/me/workspace')
      ? jsonResponse(view({ layout: { items: [cell('platform:agents', 0, 20, 12, 9), cell('platform:action', 0, 3, 6, 6)], version: 1 } }))
      : undefined));
    const { result } = renderHook(() => useWorkspace('user-a'));
    await waitFor(() => expect(result.current.layout).toEqual([cell('platform:action', 0, 0, 6, 6), cell('platform:agents', 0, 6, 12, 9)]));
  });

  it('409: gộp theo ref với bố cục tab khác vừa lưu rồi lưu lần nữa, không mất widget của tab kia', async () => {
    // Tab khác ghim thẻ mới vào góc trên trái (server dời widget khác xuống); tab này đổi cỡ widget agents.
    const other = { items: [cell('user:wg_1', 0, 0, 6, 6), cell('platform:overview', 6, 0, 6, 6),
      cell('platform:action', 0, 6, 6, 6), cell('platform:agents', 0, 12, 12, 9)], version: 2 };
    const stub = stubFetch((url, init) => {
      if (url.endsWith('/me/workspace')) return jsonResponse(view());
      if (url.endsWith('/me/workspace/layout') && init?.method === 'PUT') {
        const body = JSON.parse(String(init.body));
        return body.expected_version === 1 ? conflict(other) : jsonResponse({ items: body.items, version: 3 });
      }
      return undefined;
    });
    const { result } = renderHook(() => useWorkspace('user-a'));
    await waitFor(() => expect(result.current.layout).toEqual(BASE));
    act(() => result.current.changeLayout((items) => items.map((entry) => (
      entry.ref === 'platform:agents' ? { ...entry, w: 4, h: 6 } : entry))));
    await waitFor(() => expect(stub.callsTo('/me/workspace/layout')).toHaveLength(2));
    const retry = stub.callsTo('/me/workspace/layout')[1].body as { items: WorkspaceLayoutItem[]; expected_version: number };
    expect(retry.expected_version).toBe(2);
    expect(retry.items).toEqual([cell('user:wg_1', 0, 0, 6, 6), cell('platform:overview', 6, 0, 6, 6),
      cell('platform:action', 0, 6, 6, 6), cell('platform:agents', 0, 12, 4, 6)]);
    await waitFor(() => expect(result.current.layout).toEqual(retry.items));
    expect(result.current.saveError).toBeNull();
  });

  it('state thẻ: gom các lần lưu (debounce) thành một PUT với bản cuối', async () => {
    const stub = stubFetch((url, init) => {
      if (url.endsWith('/me/workspace')) return jsonResponse(view());
      if (url.includes('/state') && url.includes('/me/artifacts/') && init?.method === 'PUT') {
        const body = JSON.parse(String(init.body));
        return jsonResponse({ state: body.state, version: body.expected_version + 1, artifact_version: body.artifact_version });
      }
      return undefined;
    });
    const { result } = renderHook(() => useWorkspace('user-a'));
    await waitFor(() => expect(result.current.artifacts).toHaveLength(1));
    act(() => {
      result.current.saveState('user:wg_1', '1', { done: [true, true] });
      result.current.saveState('user:wg_1', '1', { done: [true, true, true] });
    });
    expect(stub.callsTo('/state')).toHaveLength(0);
    await waitFor(() => expect(stub.callsTo('/state')).toHaveLength(1), { timeout: 3000 });
    const call = stub.callsTo('/state')[0];
    expect(call.url).toContain('/me/artifacts/user%3Awg_1/state');
    expect(call.body).toEqual({ state: { done: [true, true, true] }, artifact_version: '1', expected_version: 2 });
    await waitFor(() => expect(result.current.states['user:wg_1'].version).toBe(3));
  });

  it('state 409: lấy bản mới nhất của server, dựng lại thẻ với bản đó và báo', async () => {
    const latest = { state: { done: [false] }, version: 5, artifact_version: '1' };
    stubFetch((url, init) => {
      if (url.endsWith('/me/workspace')) return jsonResponse(view());
      if (url.includes('/state') && url.includes('/me/artifacts/') && init?.method === 'PUT') return conflict(latest);
      return undefined;
    });
    const { result } = renderHook(() => useWorkspace('user-a'));
    await waitFor(() => expect(result.current.artifacts).toHaveLength(1));
    act(() => result.current.saveState('user:wg_1', '1', { done: [true, true] }));
    await waitFor(() => expect(result.current.notice).toBe('state_replaced'), { timeout: 3000 });
    expect(result.current.states['user:wg_1']).toEqual(latest);
    expect(result.current.stateEpoch['user:wg_1']).toBe(1);
  });

  it('ghim thẻ: gửi file_id (không gửi HTML), thẻ và bố cục server trả về hiện ngay', async () => {
    const pinned = { ...view().artifacts[0], ref: 'user:wg_2', artifact_id: 'wg_2', title: 'Thẻ mới' };
    const stub = stubFetch((url, init) => {
      if (url.endsWith('/me/workspace')) return jsonResponse(view());
      if (url.endsWith('/me/artifacts') && init?.method === 'POST') {
        return jsonResponse({ artifact: pinned, layout: { items: [cell('user:wg_2', 0, 0, 6, 6), cell('platform:overview', 6, 0, 6, 6),
          cell('platform:action', 0, 6, 6, 6), cell('platform:agents', 0, 12, 12, 9)], version: 2 } }, 201);
      }
      return undefined;
    });
    const { result } = renderHook(() => useWorkspace('user-a'));
    await waitFor(() => expect(result.current.layout).toEqual(BASE));
    await act(async () => { await result.current.pin('cf_9', 'Việc hôm nay'); });
    expect(stub.callsTo('/me/artifacts')[0].body).toEqual({ file_id: 'cf_9', add_to_layout: true, prompt: 'Việc hôm nay' });
    expect(result.current.layout[0]).toEqual(cell('user:wg_2', 0, 0, 6, 6));
    expect(result.current.artifacts.map((artifact) => artifact.artifact_id)).toContain('wg_2');
  });
});
