import { act, renderHook, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { useConversation } from './useConversation';
import { jsonResponse, stubFetch } from '../test/apiStub';
vi.mock('./runtimeConfig', () => ({ runtimeConfig: { pollIntervalMs: 10, pollMaxAttempts: 40 } }));

const conv = { conversation_id: 'conv-1', target_agent_id: 'agent-coordinator', created_at: '2026-09-20T00:00:00Z', version: 0 };
const baseRun = { run_id: 'run-1', agent_ref: 'agent-coordinator', child_refs: [], output_refs: [], version: 1,
  status: 'waiting_human' as const, wait_reason: 'input' as const, wait_id: 'wait-1', wait_revision: 1, proposal_id: null };
const request = { request_id: 'req-1', conversation_id: 'conv-1', requester_id: 'user-van-hanh', enqueue_sequence: 1,
  target_agent_id: 'agent-coordinator', status: 'active', run_id: 'run-1', version: 1 };
const message = (id: string, text: string) => ({ message_id: id, text, conversation_id: 'conv-1',
  sequence: 1, author_ref: 'agent-coordinator', request_id: 'req-1', run_id: 'run-1', source_refs: [], created_at: conv.created_at });

describe('Chat bền và input wait', () => {
  it('reply dùng đúng wait; tiếp tục polling trong khi worker chưa resume', async () => {
    let replied = false;
    let pollsAfterReply = 0;
    const stub = stubFetch((url, init) => {
      if (url.endsWith('/replies') && init?.method === 'POST') {
        replied = true;
        return jsonResponse({ run_id: 'run-1', wait_id: 'wait-1', wait_revision: 1, message_id: 'reply-1', correlation_id: 'corr' }, 202);
      }
      if (url.endsWith('/requests')) return jsonResponse({ items: [request] });
      if (url.endsWith('/runs/run-1')) {
        if (replied) pollsAfterReply++;
        return jsonResponse(replied && pollsAfterReply >= 2 ?
          { ...baseRun, status: 'succeeded', wait_reason: null, wait_id: null, wait_revision: null } : baseRun);
      }
      if (url.includes('/messages')) return jsonResponse({ items: [message('msg-1', pollsAfterReply >= 2 ? 'Đã hoàn tất' : 'Ngày nào?')] });
    });
    const { result } = renderHook(() => useConversation('user-van-hanh', vi.fn()));
    act(() => result.current.openConversation(conv));
    await waitFor(() => expect(result.current.runs['run-1']).toBeDefined());
    await act(async () => { await result.current.replyToRun(baseRun, 'Hôm nay'); });
    await waitFor(() => expect(result.current.history[0]?.text).toBe('Đã hoàn tất'));
    expect(pollsAfterReply).toBeGreaterThanOrEqual(2);
    const call = stub.callsTo('/replies')[0];
    expect(call.body).toEqual({ wait_id: 'wait-1', wait_revision: 1, text: 'Hôm nay' });
    expect(stub.callsTo('/messages').some(call => call.method === 'POST')).toBe(false);
  });

  it('bỏ response history cũ khi chuyển sang conversation khác', async () => {
    let resolveOld!: (response: Response) => void;
    vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/requests')) return Promise.resolve(jsonResponse({ items: [] }));
      if (url.includes('/conv-1/messages')) return new Promise<Response>(resolve => { resolveOld = resolve; });
      if (url.includes('/conv-2/messages')) return Promise.resolve(jsonResponse({ items: [message('new', 'Hội thoại mới')] }));
      throw new Error(url);
    }));
    const { result } = renderHook(() => useConversation('user-van-hanh', vi.fn()));
    act(() => result.current.openConversation(conv));
    await waitFor(() => expect(resolveOld).toBeDefined());
    act(() => result.current.openConversation({ ...conv, conversation_id: 'conv-2' }));
    await waitFor(() => expect(result.current.history[0]?.text).toBe('Hội thoại mới'));
    await act(async () => resolveOld(jsonResponse({ items: [message('old', 'Không được hiện lại')] })));
    expect(result.current.history[0].text).toBe('Hội thoại mới');
  });

  it('gửi message, loại local echo khi history đã có message đó', async () => {
    const stored = { ...message('msg-user', 'Xin chào'), author_ref: 'user-van-hanh' };
    stubFetch((url, init) => {
      if (url.endsWith('/conversations') && init?.method === 'POST') return jsonResponse(conv, 201);
      if (url.endsWith('/messages') && init?.method === 'POST') return jsonResponse({ message_id: 'msg-user', request_id: 'req-1' }, 202);
      if (url.endsWith('/requests')) return jsonResponse({ items: [{ ...request, status: 'finished' }] });
      if (url.endsWith('/runs/run-1')) return jsonResponse({ ...baseRun, status: 'succeeded', wait_reason: null });
      if (url.endsWith('/messages')) return jsonResponse({ items: [stored, message('msg-agent', 'Chào bạn')] });
    });
    const { result } = renderHook(() => useConversation('user-van-hanh', vi.fn()));
    await act(async () => { await result.current.sendMessage('Xin chào'); });
    await waitFor(() => expect(result.current.history).toHaveLength(2));
    expect(result.current.outbox).toHaveLength(0);
    act(() => result.current.openConversation(null));
    expect(result.current.history).toHaveLength(0);
    act(() => result.current.openConversation(conv));
    await waitFor(() => expect(result.current.history[1]?.text).toBe('Chào bạn'));
  });
});
