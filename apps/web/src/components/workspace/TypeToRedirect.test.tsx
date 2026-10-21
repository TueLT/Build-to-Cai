import { act, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { RequestView, RunView } from '../../api/client';
import { DEV_PERSONAS } from '../../api/identities';
import { useConversation } from '../../api/useConversation';
import { WithDirectory, MANAGER } from '../../test/fixtures';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';
import { ConversationView } from './ConversationView';

/** Spec 049: gõ khi việc của viewer đang chạy = chỉ dẫn cho agent (Enter); Alt+Enter hoặc nút xếp hàng = việc mới.
 * Dữ liệu tổng hợp. */
const LEAD = 'sample-orchestrator';
const AGENTS = [{ agent_id: LEAD, name: 'Điều phối mẫu', description: '' }];
const ROOT = { run_id: 'run-1', status: 'running', wait_reason: null, wait_id: null, wait_revision: null,
  proposal_id: null, agent_ref: LEAD, child_refs: [], output_refs: [], version: 1, has_debate: false } as unknown as RunView;
const REQUEST = { request_id: 'req-1', conversation_id: 'conv-1', requester_id: MANAGER, status: 'active',
  target_agent_id: LEAD, enqueue_sequence: 1, version: 3, run_id: 'run-1' } as RequestView;
const RUNNING = { requests: [REQUEST], runs: { 'run-1': ROOT } };
const PLACEHOLDER = 'Chỉnh hướng Điều phối mẫu đang làm… (Alt+Enter: xếp thành việc mới)';
const INSTRUCTION = 'Chỉ xem kho-b thôi (tổng hợp)';

type Props = React.ComponentProps<typeof ConversationView>;

function view(overrides: Partial<Props>) {
  const props: Props = {
    conversation: { conversation_id: 'conv-1', target_agent_id: LEAD, created_at: '2026-10-21T00:00:00Z', title: null,
      version: 1 },
    targetAgentId: LEAD, history: [], outbox: [], requests: [], runs: {},
    sending: false, replyPending: false, error: null, polling: false, pollExhausted: false,
    onResumePolling: vi.fn(), onSendMessage: vi.fn(), onOpenApproval: vi.fn(), onReply: vi.fn(),
    onPauseRequest: vi.fn(), onRedirectRun: vi.fn(),
    currentPersona: DEV_PERSONAS[MANAGER], agentOptions: AGENTS, ...overrides,
  };
  render(<WithDirectory><ConversationView {...props} /></WithDirectory>);
  return props;
}

// Ô soạn là combobox (menu "@"/"/" gắn vào ô nhập).
const composer = () => screen.getByRole('combobox', { name: PLACEHOLDER });

describe('Spec 049: gõ khi agent đang chạy = chỉnh hướng', () => {
  it('Enter gửi chữ làm chỉ dẫn cho run gốc, không xếp tin mới; nút gửi nói rõ gửi cho ai', () => {
    const props = view(RUNNING);
    expect(composer()).toHaveAttribute('placeholder', PLACEHOLDER);
    fireEvent.change(composer(), { target: { value: INSTRUCTION } });
    expect(screen.getByRole('button', { name: 'Gửi chỉ dẫn cho Điều phối mẫu' })).toBeEnabled();
    fireEvent.keyDown(composer(), { key: 'Enter' });
    expect(props.onRedirectRun).toHaveBeenCalledWith(REQUEST, ROOT, INSTRUCTION);
    expect(props.onSendMessage).not.toHaveBeenCalled();
    expect(composer()).toHaveValue('');
  });

  it('Alt+Enter hoặc nút "Xếp thành việc mới" gửi thành tin mới (chạy sau việc này)', () => {
    const props = view(RUNNING);
    fireEvent.change(composer(), { target: { value: 'Việc khác (tổng hợp)' } });
    fireEvent.keyDown(composer(), { key: 'Enter', altKey: true });
    expect(props.onSendMessage).toHaveBeenCalledWith('Việc khác (tổng hợp)');
    fireEvent.change(composer(), { target: { value: 'Việc thứ ba (tổng hợp)' } });
    fireEvent.click(screen.getByRole('button', { name: 'Xếp thành việc mới (Alt+Enter)' }));
    expect(props.onSendMessage).toHaveBeenLastCalledWith('Việc thứ ba (tổng hợp)');
    expect(props.onRedirectRun).not.toHaveBeenCalled();
  });

  it('ô nhập trống vẫn là nút Dừng; "/skill …" mở việc mới chứ không là chỉ dẫn', () => {
    const props = view(RUNNING);
    expect(screen.getByRole('button', { name: 'Dừng agent (Esc)' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Xếp thành việc mới (Alt+Enter)' })).toBeNull();
    fireEvent.change(composer(), { target: { value: '/bao-cao tuần này' } });
    fireEvent.keyDown(composer(), { key: 'Enter' });
    expect(props.onSendMessage).toHaveBeenCalledWith('/bao-cao tuần này');
    expect(props.onRedirectRun).not.toHaveBeenCalled();
  });

  it('không có việc đang chạy, có file đính kèm, đang dừng, hoặc không truyền onRedirectRun: Enter gửi tin như cũ', () => {
    const cases: Partial<Props>[] = [
      {},
      { ...RUNNING, attachments: [{ localId: 'a1', name: 'ton-kho.csv', size: 10, status: 'ready', progress: 1,
        fileId: 'cf_1' }] as Props['attachments'] },
      { ...RUNNING, onRedirectRun: undefined },
      { ...RUNNING, runs: { 'run-1': { ...ROOT, status: 'succeeded' } as RunView } },
    ];
    for (const overrides of cases) {
      const props = view(overrides);
      const input = screen.getByRole('combobox');
      expect(input).not.toHaveAttribute('placeholder', PLACEHOLDER);
      fireEvent.change(input, { target: { value: 'Tin thường (tổng hợp)' } });
      fireEvent.keyDown(input, { key: 'Enter' });
      expect(props.onSendMessage).toHaveBeenCalledWith('Tin thường (tổng hợp)');
      expect(props.onRedirectRun ?? vi.fn()).not.toHaveBeenCalled();
      document.body.innerHTML = '';
    }
  });
});

describe('Spec 049: tin chỉ dẫn cho run gốc ở luồng chính', () => {
  it('chỉ dẫn đã gửi hiện trong hội thoại với nhãn "Điều hướng việc của <agent>"; chỉ dẫn cho việc con thì không', () => {
    const base = { conversation_id: 'conv-1', author_ref: MANAGER, created_at: '2026-10-21T00:00:01Z',
      source_refs: [], request_id: 'req-1', addressed_to: [`agent:${LEAD}`] };
    const history = [
      { ...base, message_id: 'msg-open', text: 'Phân tích đơn xuất trễ (tổng hợp)', sequence: 1, run_id: null,
        addressed_to: [] },
      { ...base, message_id: 'msg:run-1:guidance:1', kind: 'guidance', text: INSTRUCTION, sequence: 2, run_id: 'run-1',
        thread_id: null },
      { ...base, message_id: 'msg:run-2:guidance:1', kind: 'guidance', text: 'Chỉ dẫn cho việc con (tổng hợp)',
        sequence: 3, run_id: 'run-2', thread_id: 'asg-1' },
    ] as unknown as Props['history'];
    view({ ...RUNNING, history });
    expect(screen.getByText(INSTRUCTION)).toBeInTheDocument();
    expect(screen.getByText('Điều hướng việc của Điều phối mẫu')).toBeInTheDocument();
    expect(screen.queryByText('Chỉ dẫn cho việc con (tổng hợp)')).toBeNull();
  });

  it('chỉ dẫn tới sau câu trả lời cuối (tin mở việc mới) ghi rõ đã thành việc #n', () => {
    const late = { ...REQUEST, request_id: 'req-2', status: 'queued', run_id: null, enqueue_sequence: 2,
      task_number: 2 } as RequestView;
    const history = [{ conversation_id: 'conv-1', author_ref: MANAGER, created_at: '2026-10-21T00:00:02Z',
      source_refs: [], message_id: 'msg:run-1:guidance:1', kind: 'guidance', text: INSTRUCTION, sequence: 2,
      run_id: 'run-1', request_id: 'req-2', thread_id: null, addressed_to: [`agent:${LEAD}`] }] as unknown as Props['history'];
    view({ requests: [{ ...REQUEST, status: 'finished' } as RequestView, late],
      runs: { 'run-1': { ...ROOT, status: 'succeeded' } as RunView }, history });
    expect(screen.getByText('Gửi khi Điều phối mẫu đã trả lời xong · thành việc #2')).toBeInTheDocument();
  });
});

describe('Spec 049: useConversation.steer với fallbackToMessage', () => {
  const CONVERSATION = { conversation_id: 'conv-1', target_agent_id: LEAD, created_at: '2026-10-21T00:00:00Z',
    version: 1, title: null };

  function stubApi(guidanceStatus: number) {
    return stubFetch((url, init) => {
      if (url.includes('/guidance')) {
        return guidanceStatus === 202
          ? jsonResponse({ run_id: 'run-1', message_id: 'msg:run-1:guidance:1', correlation_id: 'c' }, 202)
          : errorResponse(guidanceStatus, 'conflict', 'request của run không còn active');
      }
      if (url.includes('/messages') && init?.method === 'POST') {
        return jsonResponse({ request_id: 'req-2', message_id: 'msg-2', conversation_id: 'conv-1', status: 'queued',
          correlation_id: 'c' }, 202);
      }
      if (url.includes('/requests')) return jsonResponse({ items: [], next_cursor: null });
      if (url.includes('/messages')) return jsonResponse({ items: [], next_cursor: null });
      return errorResponse(404, 'not_found', url);
    });
  }

  it('chỉ dẫn tới khi việc đã xong (409) → gửi chữ thành tin mới, không báo lỗi', async () => {
    const stub = stubApi(409);
    const hook = renderHook(() => useConversation(MANAGER, vi.fn(), { revision: 0, fallback: false }));
    act(() => hook.result.current.openConversation(CONVERSATION));
    await act(() => hook.result.current.steer(REQUEST, ROOT, INSTRUCTION, undefined, { fallbackToMessage: true }));
    const posted = stub.calls.find((call) => call.method === 'POST' && call.url.endsWith('/conversations/conv-1/messages'));
    expect((posted?.body as { text?: string } | undefined)?.text).toBe(INSTRUCTION);
    expect(hook.result.current.error).toBeNull();
  });

  it('không có fallbackToMessage (nút Điều hướng của việc con): 409 là lỗi, không gửi tin', async () => {
    const stub = stubApi(409);
    const hook = renderHook(() => useConversation(MANAGER, vi.fn(), { revision: 0, fallback: false }));
    act(() => hook.result.current.openConversation(CONVERSATION));
    // Lần đọc đầu của hội thoại xong trước (nó xóa lỗi cũ khi thành công).
    await waitFor(() => expect(stub.callsTo('/requests').length).toBeGreaterThan(0));
    await act(() => hook.result.current.steer(REQUEST, ROOT, INSTRUCTION));
    expect(stub.calls.some((call) => call.method === 'POST' && call.url.endsWith('/messages'))).toBe(false);
    expect(hook.result.current.error?.status).toBe(409);
  });
});
