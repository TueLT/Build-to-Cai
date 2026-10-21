import { renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import type { RunActivityView } from './client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { applyReasoningDelta, reasoningKey } from './useRunActivity';
import { isRootFirstStep, parseReasoningDelta, useWorkspaceStream, type ReasoningDelta } from './useWorkspaceStream';

/** Spec 025: frame tạm `run.reasoning_delta` và event dòng hoạt động trên SSE; dữ liệu FIXTURE tổng hợp. */
const DELTA: ReasoningDelta = { conversation_id: 'conv-1', run_id: 'run-a', root_run_id: 'run-root', step_no: 2,
  stream_id: 'st-1', seq: 0, delta: 'Nghĩ ', done: false };

describe('tóm tắt suy nghĩ tạm', () => {
  it('parse đúng hình dạng, bỏ frame sai', () => {
    expect(parseReasoningDelta({ ...DELTA })).toEqual(DELTA);
    expect(parseReasoningDelta({ ...DELTA, step_no: 0 })).toBeNull();
    expect(parseReasoningDelta({ ...DELTA, root_run_id: '' })).toBeNull();
    expect(parseReasoningDelta({ ...DELTA, seq: -1 })).toBeNull();
    expect(parseReasoningDelta({ ...DELTA, done: 'yes' })).toBeNull();
  });

  it('ghép theo seq của từng bước; hụt seq hoặc vào giữa stream thì bỏ phần tạm', () => {
    let drafts = applyReasoningDelta({}, DELTA);
    drafts = applyReasoningDelta(drafts, { ...DELTA, seq: 1, delta: 'tiếp.', done: true });
    expect(drafts[reasoningKey('run-a', 2)]).toMatchObject({ text: 'Nghĩ tiếp.', broken: false, done: true });
    expect(applyReasoningDelta(drafts, { ...DELTA, seq: 5, stream_id: 'st-1' })[reasoningKey('run-a', 2)].broken).toBe(true);
    expect(applyReasoningDelta({}, { ...DELTA, seq: 3 })[reasoningKey('run-a', 2)].broken).toBe(true);
    const other = applyReasoningDelta(drafts, { ...DELTA, step_no: 3, delta: 'Bước ba' });
    expect(other[reasoningKey('run-a', 3)].text).toBe('Bước ba');
    expect(other[reasoningKey('run-a', 2)].text).toBe('Nghĩ tiếp.');
  });
});

function sseBody(frames: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const frame of frames) controller.enqueue(encoder.encode(frame));
      // Giữ kết nối mở: test tự unmount.
    },
  });
}

describe('bước đầu của run gốc', () => {
  it('chỉ run.step_started bước 1 của chính run gốc mới làm hội thoại đọc lại', () => {
    const payload = { root_run_id: 'run-root', run_id: 'run-root', step_no: 1 };
    expect(isRootFirstStep('run.step_started', { payload })).toBe(true);
    expect(isRootFirstStep('run.step_started', { payload: { ...payload, step_no: 2 } })).toBe(false);
    expect(isRootFirstStep('run.step_started', { payload: { ...payload, run_id: 'run-child' } })).toBe(false);
    expect(isRootFirstStep('run.step_finished', { payload })).toBe(false);
  });
});

describe('useWorkspaceStream với event dòng hoạt động', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('event dòng hoạt động không tăng revision, chỉ báo listener theo run gốc; delta suy nghĩ đi riêng', async () => {
    const step = { event_id: 'evt-1', event_type: 'run.step_started', payload: { root_run_id: 'run-root' } };
    const frames = [
      'event: ready\ndata: {"frame_type":"ready","cursor":"c0"}\n\n',
      `event: run.step_started\nid: c1\ndata: ${JSON.stringify(step)}\n\n`,
      `event: run.reasoning_delta\ndata: ${JSON.stringify(DELTA)}\n\n`,
    ];
    vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response(sseBody(frames), {
      status: 200, headers: { 'content-type': 'text/event-stream' } }))));
    const signals: unknown[] = [];
    const deltas: unknown[] = [];
    const { result, unmount } = renderHook(() => useWorkspaceStream('user-sample-manager'));
    result.current.subscribeActivity((signal) => signals.push(signal));
    result.current.subscribeReasoningDeltas((event) => deltas.push(event));
    await waitFor(() => expect(result.current.status).toBe('live'));
    await waitFor(() => expect(signals).toContainEqual({ kind: 'changed', rootRunId: 'run-root' }));
    await waitFor(() => expect(deltas).toContainEqual({ kind: 'delta', delta: DELTA }));
    // Chỉ `ready` làm tăng revision (một lần), event dòng hoạt động thì không.
    await waitFor(() => expect(result.current.revision).toBe(1));
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(result.current.revision).toBe(1);
    unmount();
  });

  it('Spec 140 §5: notification.created báo id cho listener một lần dù frame lặp', async () => {
    const created = { event_id: 'evt-2', event_type: 'notification.created',
      payload: { notification_id: 'ntf-1', sequence: 3 } };
    const frame = `event: notification.created\nid: c2\ndata: ${JSON.stringify(created)}\n\n`;
    vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response(sseBody([
      'event: ready\ndata: {"frame_type":"ready","cursor":"c0"}\n\n', frame, frame]), {
      status: 200, headers: { 'content-type': 'text/event-stream' } }))));
    const ids: string[] = [];
    const { result, unmount } = renderHook(() => useWorkspaceStream('user-sample-manager'));
    result.current.subscribeNotifications((id) => ids.push(id));
    await waitFor(() => expect(ids).toEqual(['ntf-1']));
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(ids).toEqual(['ntf-1']);
    unmount();
  });
});

describe('useRunActivity với cây run đã kết thúc', () => {
  afterEach(() => vi.restoreAllMocks());

  it('settled: đọc một lần, không đọc lại khi revision tăng; chưa kết thúc thì vẫn đọc lại', async () => {
    const client = await import('./client');
    const spy = vi.spyOn(client, 'getRunActivity').mockImplementation(() =>
      Promise.resolve({ root_run_id: 'run-root', items: [] } as unknown as RunActivityView));
    const { createElement } = await import('react');
    const { WorkspaceStreamContext } = await import('./useWorkspaceStream');
    const { useRunActivity } = await import('./useRunActivity');
    const stream = (revision: number) => ({
      revision, status: 'live' as const, retry: () => {}, subscribeAnswerDeltas: () => () => {},
      subscribeReasoningDeltas: () => () => {}, subscribeActivity: () => () => {}, subscribeTyping: () => () => {},
      subscribePlanDrafting: () => () => {}, subscribeNotifications: () => () => {},
    });
    let revision = 0;
    const wrapper = ({ children }: { children: ReactNode }) =>
      createElement(WorkspaceStreamContext.Provider, { value: stream(revision) }, children);
    const settled = renderHook(() => useRunActivity('run-root', 'user-sample-manager', false, true, true), { wrapper });
    await waitFor(() => expect(settled.result.current.view).not.toBeNull());
    expect(spy).toHaveBeenCalledTimes(1);
    for (revision = 1; revision <= 3; revision += 1) settled.rerender();
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(spy).toHaveBeenCalledTimes(1);
    settled.unmount();

    spy.mockClear();
    revision = 0;
    const live = renderHook(() => useRunActivity('run-root', 'user-sample-manager', true, true, false), { wrapper });
    await waitFor(() => expect(spy).toHaveBeenCalledTimes(1));
    revision = 1; live.rerender();
    await waitFor(() => expect(spy).toHaveBeenCalledTimes(2));
    live.unmount();
  });
});
