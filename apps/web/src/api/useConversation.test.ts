import { act, renderHook, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { describeApiError } from './client';
import { useConversation } from './useConversation';
import { errorResponse, jsonResponse, stubFetch } from '../test/apiStub';

const CONVERSATION = { conversation_id: 'conv-1', target_agent_id: 'sample-orchestrator', created_at: '2026-09-25T00:00:00Z', version: 1, title: null };
const MESSAGE = { message_id: 'msg-1', conversation_id: 'conv-1', author_ref: 'user-sample-manager', text: 'Xin chào',
  created_at: '2026-09-25T00:00:00Z', sequence: 1, source_refs: [], request_id: 'req-1', run_id: null };
const REQUEST = { request_id: 'req-1', conversation_id: 'conv-1', requester_id: 'user-sample-manager', status: 'finished',
  target_agent_id: 'sample-orchestrator', enqueue_sequence: 1, version: 2, run_id: null };

function stubConversation() {
  const state = { mode: 'ok' as 'ok' | 'unavailable' | 'network' | 'forbidden' };
  stubFetch((url) => {
    if (state.mode === 'unavailable') return errorResponse(503, 'unavailable', 'DB tạm không sẵn sàng');
    if (state.mode === 'forbidden') return errorResponse(403, 'forbidden', 'Không đủ quyền');
    if (url.includes('/requests')) return jsonResponse({ items: [REQUEST], next_cursor: null });
    if (url.includes('/messages')) return jsonResponse({ items: [MESSAGE], next_cursor: null });
    return undefined;
  });
  return state;
}

function setup() {
  const state = stubConversation();
  const hook = renderHook(() => useConversation('user-sample-manager', vi.fn(), { revision: 0, fallback: false }));
  act(() => hook.result.current.openConversation(CONVERSATION));
  return { state, hook };
}

describe('useConversation', () => {
  it('lỗi tạm thời (5xx) giữ nguyên history/request đã đọc, chỉ báo lỗi', async () => {
    const { state, hook } = setup();
    await waitFor(() => expect(hook.result.current.history).toHaveLength(1));
    state.mode = 'unavailable';
    act(() => hook.result.current.startPolling());
    await waitFor(() => expect(hook.result.current.error?.status).toBe(503));
    expect(hook.result.current.history.map((item) => item.message_id)).toEqual(['msg-1']);
    expect(hook.result.current.requests.map((item) => item.request_id)).toEqual(['req-1']);

    // Hết lỗi: đọc lại thành công và xóa lỗi.
    state.mode = 'ok';
    act(() => hook.result.current.startPolling());
    await waitFor(() => expect(hook.result.current.error).toBeNull());
    expect(hook.result.current.history).toHaveLength(1);
  });

  it('lỗi mạng cũng không xóa nội dung', async () => {
    const { hook } = setup();
    await waitFor(() => expect(hook.result.current.history).toHaveLength(1));
    vi.stubGlobal('fetch', vi.fn(() => Promise.reject(new TypeError('Failed to fetch'))));
    act(() => hook.result.current.startPolling());
    await waitFor(() => expect(hook.result.current.error?.kind).toBe('network'));
    expect(hook.result.current.history).toHaveLength(1);
  });

  it('403/404 (quyền bị thu hồi) bỏ nội dung đang giữ', async () => {
    const { state, hook } = setup();
    await waitFor(() => expect(hook.result.current.history).toHaveLength(1));
    state.mode = 'forbidden';
    act(() => hook.result.current.startPolling());
    await waitFor(() => expect(hook.result.current.error?.status).toBe(403));
    expect(hook.result.current.history).toEqual([]);
    expect(hook.result.current.requests).toEqual([]);
  });

  it('phân xử tranh luận (Spec 019) gửi judgment cùng đúng wait; reply thường không gửi judgment', async () => {
    const stub = stubFetch((url, init) => {
      if (url.includes('/replies') && init?.method === 'POST') {
        return jsonResponse({ run_id: 'run-1', wait_id: 'w', wait_revision: 1, message_id: 'm', correlation_id: 'c' }, 202);
      }
      if (url.includes('/requests')) return jsonResponse({ items: [REQUEST], next_cursor: null });
      if (url.includes('/messages')) return jsonResponse({ items: [MESSAGE], next_cursor: null });
      return undefined;
    });
    const hook = renderHook(() => useConversation('user-sample-manager', vi.fn(), { revision: 0, fallback: false }));
    act(() => hook.result.current.openConversation(CONVERSATION));
    const run = { run_id: 'run-1', status: 'waiting_human' as const, wait_reason: 'input' as const,
      wait_id: 'run-1:debate-judgment:1', wait_revision: 1, proposal_id: null, agent_ref: 'debate-moderator',
      child_refs: [], output_refs: [], version: 1, has_debate: true };
    await act(() => hook.result.current.replyToRun(run, 'Chọn B', { choice: 'side', participant_id: 'option-b-advocate' }));
    await act(() => hook.result.current.replyToRun({ ...run, wait_id: 'run-1:input:1' }, 'Trả lời thường'));
    const bodies = stub.callsTo('/replies').map((call) => call.body);
    expect(bodies).toEqual([
      { wait_id: 'run-1:debate-judgment:1', wait_revision: 1, text: 'Chọn B',
        judgment: { choice: 'side', participant_id: 'option-b-advocate' } },
      { wait_id: 'run-1:input:1', wait_revision: 1, text: 'Trả lời thường' },
    ]);
  });

  it('Spec 086: thẻ trắc nghiệm gửi `choice_answers` thay `text` (có Idempotency-Key); 422 trả lỗi cho thẻ, không lên banner', async () => {
    let invalid = false;
    const stub = stubFetch((url, init) => {
      if (url.includes('/replies') && init?.method === 'POST') {
        return invalid ? errorResponse(422, 'invalid_choice_answer', 'câu 0 chỉ chọn một')
          : jsonResponse({ run_id: 'run-1', wait_id: 'w', wait_revision: 1, message_id: 'm', correlation_id: 'c' }, 202);
      }
      if (url.includes('/requests')) return jsonResponse({ items: [REQUEST], next_cursor: null });
      if (url.includes('/messages')) return jsonResponse({ items: [MESSAGE], next_cursor: null });
      return undefined;
    });
    const hook = renderHook(() => useConversation('user-sample-manager', vi.fn(), { revision: 0, fallback: false }));
    act(() => hook.result.current.openConversation(CONVERSATION));
    const run = { run_id: 'run-1', status: 'waiting_human' as const, wait_reason: 'input' as const,
      wait_id: 'run-1:input:1', wait_revision: 1, proposal_id: null, agent_ref: 'sample-orchestrator',
      child_refs: [], output_refs: [], version: 1, has_debate: false };
    const answers = [{ question_index: 0, selected: [1] }, { question_index: 1, selected: [], other_text: 'Kho C' }];
    let result: unknown;
    await act(async () => { result = await hook.result.current.replyToRun(run, answers); });
    expect(result).toBeNull();
    const [call] = stub.callsTo('/runs/run-1/replies');
    expect(call.body).toEqual({ wait_id: 'run-1:input:1', wait_revision: 1, choice_answers: answers });
    expect(call.headers['Idempotency-Key']).toBeTruthy();

    invalid = true;
    await act(async () => { result = await hook.result.current.replyToRun({ ...run, wait_revision: 2 }, answers); });
    expect(result).toMatchObject({ status: 422, code: 'invalid_choice_answer' });
    expect(hook.result.current.error).toBeNull();
    // Trả lời bằng chữ vẫn báo lỗi ở banner như cũ.
    await act(async () => { result = await hook.result.current.replyToRun({ ...run, wait_revision: 3 }, 'kho-a'); });
    expect(hook.result.current.error?.status).toBe(422);
  });

  it('hủy request đang chờ (Spec 030 B1) gửi đúng version rồi đọc lại hội thoại; 409 hiện lỗi', async () => {
    let conflict = false;
    const stub = stubFetch((url, init) => {
      if (url.includes('/cancel-waiting') && init?.method === 'POST') {
        return conflict ? errorResponse(409, 'conflict', 'request đang được xử lý')
          : jsonResponse({ ...REQUEST, status: 'cancelled', version: 3, failure_code: 'request_cancelled' });
      }
      if (url.includes('/requests')) return jsonResponse({ items: [REQUEST], next_cursor: null });
      if (url.includes('/messages')) return jsonResponse({ items: [MESSAGE], next_cursor: null });
      return undefined;
    });
    const hook = renderHook(() => useConversation('user-sample-manager', vi.fn(), { revision: 0, fallback: false }));
    act(() => hook.result.current.openConversation(CONVERSATION));
    await waitFor(() => expect(hook.result.current.history).toHaveLength(1));
    const reads = stub.callsTo('/conversations/conv-1/requests').length;
    const active = { ...REQUEST, status: 'active', version: 2, run_id: 'run-1' };
    await act(() => hook.result.current.cancelWaiting(active));
    expect(stub.callsTo('/requests/req-1/cancel-waiting').map((call) => call.body)).toEqual([{ expected_version: 2 }]);
    await waitFor(() => expect(stub.callsTo('/conversations/conv-1/requests').length).toBeGreaterThan(reads));
    conflict = true;
    await act(() => hook.result.current.cancelWaiting(active));
    expect(hook.result.current.error?.status).toBe(409);
  });

  it('issue #169: hủy request đang xếp hàng chờ thử lại gửi đúng version rồi đọc lại hội thoại', async () => {
    const stub = stubFetch((url, init) => {
      if (url.includes('/requests/req-1/cancel') && init?.method === 'POST') {
        return jsonResponse({ ...REQUEST, status: 'cancelled', version: 4 });
      }
      if (url.includes('/requests')) return jsonResponse({ items: [REQUEST], next_cursor: null });
      if (url.includes('/messages')) return jsonResponse({ items: [MESSAGE], next_cursor: null });
      return undefined;
    });
    const hook = renderHook(() => useConversation('user-sample-manager', vi.fn(), { revision: 0, fallback: false }));
    act(() => hook.result.current.openConversation(CONVERSATION));
    await waitFor(() => expect(hook.result.current.history).toHaveLength(1));
    const reads = stub.callsTo('/conversations/conv-1/requests').length;
    const retrying = { ...REQUEST, status: 'queued', version: 3, next_attempt_at: '2030-01-01T00:05:00Z' };
    await act(() => hook.result.current.cancelQueued(retrying));
    expect(stub.callsTo('/requests/req-1/cancel').map((call) => call.body)).toEqual([{ expected_version: 3 }]);
    await waitFor(() => expect(stub.callsTo('/conversations/conv-1/requests').length).toBeGreaterThan(reads));
    expect(hook.result.current.error).toBeNull();
  });

  it('tạm dừng / tiếp tục (Spec 045) gửi đúng version và chỉ dẫn, cập nhật pause_state rồi đọc lại; 409 hiện lỗi', async () => {
    let conflict = false;
    const stub = stubFetch((url, init) => {
      if (url.includes('/pause') && init?.method === 'POST') {
        return conflict ? errorResponse(409, 'conflict', 'request không có việc đang chạy')
          : jsonResponse({ ...REQUEST, status: 'active', run_id: 'run-1', pause_state: 'pausing' });
      }
      if (url.includes('/resume') && init?.method === 'POST') {
        return jsonResponse({ ...REQUEST, status: 'active', run_id: 'run-1', pause_state: null });
      }
      if (url.includes('/requests')) return jsonResponse({ items: [REQUEST], next_cursor: null });
      if (url.includes('/messages')) return jsonResponse({ items: [MESSAGE], next_cursor: null });
      return undefined;
    });
    const hook = renderHook(() => useConversation('user-sample-manager', vi.fn(), { revision: 0, fallback: false }));
    act(() => hook.result.current.openConversation(CONVERSATION));
    await waitFor(() => expect(hook.result.current.history).toHaveLength(1));
    const active = { ...REQUEST, status: 'active', version: 2, run_id: 'run-1' };
    await act(() => hook.result.current.pause(active));
    expect(stub.callsTo('/requests/req-1/pause').map((call) => call.body)).toEqual([{ expected_version: 2 }]);

    await act(() => hook.result.current.resume(active, 'Chỉ xét kho B'));
    await act(() => hook.result.current.resume(active));
    expect(stub.callsTo('/requests/req-1/resume').map((call) => call.body)).toEqual([
      { expected_version: 2, text: 'Chỉ xét kho B' }, { expected_version: 2 }]);
    conflict = true;
    await act(() => hook.result.current.pause(active));
    expect(hook.result.current.error?.status).toBe(409);
  });

  it('agent đích mặc định lấy từ danh sách agent khi có; không có agent thì không gửi', async () => {
    stubConversation();
    const hook = renderHook(({ agent }) => useConversation('user-sample-manager', vi.fn(), { revision: 0, fallback: false }, agent),
      { initialProps: { agent: '' } });
    expect(hook.result.current.targetAgentId).toBe('');
    await act(() => hook.result.current.sendMessage('Xin chào'));
    expect(hook.result.current.error?.code).toBe('no_target_agent');
    // Banner nói người dùng cần làm gì, không phải câu "thông tin gửi lên chưa hợp lệ" chung của 422.
    expect(describeApiError(hook.result.current.error!)).toBe('Chưa chọn agent để giao việc. Hãy chọn một agent rồi gửi lại.');
    hook.rerender({ agent: 'sample-orchestrator' });
    await waitFor(() => expect(hook.result.current.targetAgentId).toBe('sample-orchestrator'));
  });

  it('mặc định tính lại khi danh bạ tải xong (agent về trước member); agent người dùng chọn thì giữ', () => {
    stubConversation();
    const hook = renderHook(({ agent }) => useConversation('user-sample-manager', vi.fn(), { revision: 0, fallback: false }, agent),
      { initialProps: { agent: 'policy-reader' } });
    expect(hook.result.current.targetAgentId).toBe('policy-reader');
    // Member tải xong: mặc định chuyển sang đỉnh tuyến báo cáo, không dính giá trị tạm.
    hook.rerender({ agent: 'sample-orchestrator' });
    expect(hook.result.current.targetAgentId).toBe('sample-orchestrator');
    act(() => hook.result.current.setTargetAgentId('stock-analyst'));
    hook.rerender({ agent: 'policy-reader' });
    expect(hook.result.current.targetAgentId).toBe('stock-analyst');
    // Mở hội thoại mới (rỗng) thì quay về mặc định.
    act(() => hook.result.current.openConversation(null));
    expect(hook.result.current.targetAgentId).toBe('policy-reader');
  });
});

describe('useConversation — phòng "@-only" (phòng vòng 2, mục A)', () => {
  const ROOM = { ...CONVERSATION, kind: 'room' as const, room_id: 'phong-mau' };

  function roomSetup(receipt: Record<string, unknown>) {
    const stub = stubFetch((url, init) => {
      if (init?.method === 'POST' && url.includes('/messages')) return jsonResponse({ conversation_id: 'conv-1',
        correlation_id: 'corr-1', message_id: 'msg-2', ...receipt }, 202);
      if (url.includes('/requests')) return jsonResponse({ items: [], next_cursor: null });
      if (url.includes('/messages')) return jsonResponse({ items: [], next_cursor: null });
      if (url.includes('/threads')) return jsonResponse({ items: [], next_cursor: null });
      return undefined;
    });
    const hook = renderHook(() => useConversation('user-sample-manager', vi.fn(), { revision: 0, fallback: false }));
    act(() => hook.result.current.openConversation(ROOM));
    return { stub, hook };
  }
  const posted = (stub: ReturnType<typeof stubFetch>) =>
    stub.calls.find((call) => call.method === 'POST' && call.url.includes('/messages'))?.body as Record<string, unknown>;

  it('tin không @ agent: không gửi `target_agent_id`; receipt "posted" (không request) → tin không có "đang viết"', async () => {
    const { stub, hook } = roomSetup({ request_id: null, request_ids: [], status: 'posted' });
    await act(() => hook.result.current.sendMessage('Chao ca nha'));
    expect(posted(stub)).toEqual({ text: 'Chao ca nha' });
    expect(hook.result.current.outbox[0]).toMatchObject({ messageId: 'msg-2', posted: true, requestIds: [] });
    expect(hook.result.current.outbox[0].requestId).toBeUndefined();
  });

  it('nhắc nhiều agent: gửi `mentions`, không `target_agent_id`; mỗi agent một request (`request_ids`)', async () => {
    const { stub, hook } = roomSetup({ request_id: 'req-a', request_ids: ['req-a', 'req-b'], status: 'queued' });
    await act(() => hook.result.current.sendMessage('@A01 @A02 xem giup', { mentions: ['agent:a01', 'agent:a02'] }));
    expect(posted(stub)).toEqual({ text: '@A01 @A02 xem giup', mentions: ['agent:a01', 'agent:a02'] });
    expect(hook.result.current.outbox[0]).toMatchObject({ requestId: 'req-a', requestIds: ['req-a', 'req-b'], posted: false });
  });

  it('nhắn tiếp trong luồng vẫn gửi `target_agent_id` + `follow_up_assignment_id`', async () => {
    const { stub, hook } = roomSetup({ request_id: 'req-f', status: 'queued' });
    await act(() => hook.result.current.sendMessage('Xem them', { targetAgentId: 'stock-analyst', followUpAssignmentId: 'asg-1' }));
    expect(posted(stub)).toEqual({ text: 'Xem them', target_agent_id: 'stock-analyst', follow_up_assignment_id: 'asg-1' });
  });
});

describe('useConversation — đọc lại khi có event SSE', () => {
  it('run đã kết thúc không GET lại; mở hội thoại có sẵn và dữ liệu không đổi thì không đọc lại danh sách (onChanged)', async () => {
    const run = { run_id: 'run-1', status: 'succeeded', wait_reason: null, wait_id: null, wait_revision: null, proposal_id: null,
      agent_ref: 'sample-orchestrator', child_refs: [], output_refs: [], version: 3 };
    let messages = [MESSAGE];
    const stub = stubFetch((url) => {
      if (url.includes('/requests')) return jsonResponse({ items: [{ ...REQUEST, run_id: 'run-1' }], next_cursor: null });
      if (url.includes('/messages')) return jsonResponse({ items: messages, next_cursor: null });
      if (url.includes('/runs/run-1')) return jsonResponse(run);
      return undefined;
    });
    const onChanged = vi.fn();
    const hook = renderHook(({ revision }) => useConversation('user-sample-manager', onChanged, { revision, fallback: false }),
      { initialProps: { revision: 0 } });
    act(() => hook.result.current.openConversation(CONVERSATION));
    await waitFor(() => expect(hook.result.current.runs['run-1']).toBeDefined());
    await waitFor(() => expect(hook.result.current.polling).toBe(false));
    const history = hook.result.current.history;
    const runs = hook.result.current.runs;
    expect(stub.callsTo('/runs/run-1')).toHaveLength(1);
    // Lần đọc đầu sau khi mở chỉ là tải nội dung: danh sách task/thông báo/hội thoại vừa đọc lúc vào app.
    expect(onChanged).not.toHaveBeenCalled();

    const reads = stub.callsTo('/conversations/conv-1/messages').length;
    hook.rerender({ revision: 1 });
    await waitFor(() => expect(stub.callsTo('/conversations/conv-1/messages').length).toBeGreaterThan(reads));
    await waitFor(() => expect(hook.result.current.polling).toBe(false));
    expect(stub.callsTo('/runs/run-1')).toHaveLength(1);
    expect(hook.result.current.history).toBe(history);
    expect(hook.result.current.runs).toBe(runs);
    expect(onChanged).not.toHaveBeenCalled();

    // Event SSE mang nội dung mới: đọc lại danh sách một lần.
    messages = [MESSAGE, { ...MESSAGE, message_id: 'msg-2', sequence: MESSAGE.sequence + 1 }];
    hook.rerender({ revision: 2 });
    await waitFor(() => expect(hook.result.current.history).toHaveLength(2));
    await waitFor(() => expect(onChanged).toHaveBeenCalledTimes(1));
  });
});
