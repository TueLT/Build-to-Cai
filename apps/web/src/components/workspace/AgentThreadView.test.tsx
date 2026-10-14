import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { WithDirectory, MANAGER } from '../../test/fixtures';
import { jsonResponse, stubFetch } from '../../test/apiStub';
import { AgentThreadView } from './AgentThreadView';

/** Dữ liệu tổng hợp cho test khung việc toàn trang (Spec 037 route, Spec 055 §3); không phải dữ liệu thật. */
const ORCH = 'sample-orchestrator';
const CHILD = 'stock-analyst';
const AT = '2026-09-25T00:00:00Z';

function item(kind: string, author: string, text: string | null, extra: Record<string, unknown> = {}) {
  return { item_id: `${kind}-1`, kind, author_ref: author, text, created_at: AT, message_id: null, source_refs: [],
    attachments: [], in_main_conversation: false, to_agent_ref: null, sub_thread_id: null, task_id: null,
    failure_code: null, ...extra };
}

const THREAD = {
  thread_id: 'asg-1', conversation_id: 'conv-1', parent_thread_id: null, depth: 0, root_run_id: 'run-1',
  request_id: 'req-1', parent_run_id: 'run-1', child_run_id: 'run-child', from_agent_ref: ORCH, to_agent_ref: CHILD,
  objective_preview: 'Doc so lieu kho a', status: 'done', wait_reason: null, message_count: 3, created_at: AT,
  updated_at: '2026-09-25T00:00:42Z', objective: 'Doc so lieu kho a (day du)', with_state: 'done', with_ref: null,
  result_preview: 'So lieu kho a on dinh. Chi tiet sau.', requester_ref: MANAGER,
  items: [
    item('handoff', ORCH, 'Doc so lieu kho a', { to_agent_ref: CHILD }),
    item('progress', CHILD, 'Dang doc so lieu kho a'),
    item('delegation', CHILD, 'Doi chieu quy dinh', { to_agent_ref: 'policy-reader', sub_thread_id: 'asg-2' }),
    item('question', CHILD, 'Kho nao?', { in_main_conversation: true, message_id: 'msg-q' }),
    item('reply', MANAGER, 'Kho a', { in_main_conversation: true, message_id: 'msg-r' }),
    item('result', CHILD, 'So lieu kho a on dinh', { message_id: 'msg-f' }),
  ],
};

function renderThread() {
  stubFetch((url) => (url.includes('/conversations/conv-1/threads/asg-1') ? jsonResponse(THREAD) : undefined));
  const onOpenThread = vi.fn();
  const onOpenConversation = vi.fn();
  render(
    <WithDirectory>
      <AgentThreadView conversationId="conv-1" threadId="asg-1" devUser={MANAGER} onOpenThread={onOpenThread}
        onOpenConversation={onOpenConversation} />
    </WithDirectory>
  );
  return { onOpenThread, onOpenConversation };
}

describe('AgentThreadView — khung việc toàn trang (Spec 055 §3)', () => {
  it('brief, giao bởi / cho ai, trạng thái, mọi tin của việc theo thứ tự; không có khung soạn tin', async () => {
    renderThread();
    // Phản hồi #2: tiêu đề là agent NHẬN việc ("Luồng · <agent>"), không phải agent giao.
    expect(await screen.findByRole('heading', { name: 'Luồng · Phân tích mẫu' })).toBeInTheDocument();
    expect(screen.getByTestId('task-brief')).toHaveTextContent('Doc so lieu kho a (day du)');
    const panel = screen.getByTestId('task-panel');
    expect(within(panel).getByText('Giao bởi').nextElementSibling).toHaveTextContent(/^Điều phối mẫu · \d{2}:\d{2}$/);
    // "Cho": người yêu cầu là nhãn màu người (cùng màu với @nhắc của người).
    const forWhom = within(panel).getByText('Cho').nextElementSibling!;
    expect(within(forWhom as HTMLElement).getByTestId('mention')).toHaveTextContent('Trưởng vận hành kho');
    expect(within(forWhom as HTMLElement).getByTestId('mention')).toHaveClass('mention-person');
    // Trạng thái: "Xong · thời lượng" (không bao giờ có trần bước).
    expect(screen.getByTestId('task-status')).toHaveTextContent('Xong · 42 giây');
    // Route toàn trang: luồng chỉ xem, không có khung soạn.
    expect(screen.queryByRole('textbox')).toBeNull();
    expect(screen.queryByTestId('thread-composer')).toBeNull();
    const log = screen.getByRole('log', { name: 'Diễn biến của việc' });
    expect(within(log).getAllByTestId('thread-item').map((node) => node.getAttribute('data-kind'))).toEqual(
      ['progress', 'question', 'reply', 'result']);
    // Sửa đổi 12/10/2026: câu tiến độ của con là chữ thường như ở luồng chính (không còn dấu "⎿").
    const note = within(log).getByText('Dang doc so lieu kho a');
    expect(note).toHaveAttribute('data-kind', 'progress');
    expect(note).toHaveTextContent(/^Dang doc so lieu kho a$/);
    expect(within(log).getByTestId('task-nested')).toHaveTextContent('Phân tích mẫu → @policy-reader');
  });

  it('mở việc lồng trong cùng khung (route của việc lồng) và quay về hội thoại', async () => {
    const { onOpenThread, onOpenConversation } = renderThread();
    fireEvent.click(await screen.findByTestId('task-nested'));
    expect(onOpenThread).toHaveBeenCalledWith('conv-1', 'asg-2');
    fireEvent.click(screen.getByRole('button', { name: /Về cuộc trò chuyện chính/ }));
    expect(onOpenConversation).toHaveBeenCalledWith('conv-1');
  });

  it('khung việc không còn thẻ "Chạy code trong sandbox" (sửa đổi 12/10, code xem ở dòng vết); chip nguồn đang tắt (SHOW_ANSWER_DETAILS)', async () => {
    const SOURCE = { source_id: 'kho-quy-dinh', connection_ref: 'workspace_drive', provider: 'google', locator: 'google-drive://kho-quy-dinh',
      source_version: 'v1', content_hash: 'h', citation_ref: 'kho-quy-dinh', synthetic: true, access_ref: 'kho-quy-dinh' };
    const view = { ...THREAD, items: [THREAD.items[0], item('result', CHILD, 'So lieu kho a on dinh', { source_refs: [SOURCE] })] };
    stubFetch((url) => {
      if (url.includes('/conversations/conv-1/threads/asg-1')) return jsonResponse(view);
      if (url.includes('/runs/run-child/sandbox-executions')) return jsonResponse({ run_id: 'run-child', items: [
        { call_id: 'ci_1', source_id: 'sandbox:ci_1', agent_ref: CHILD, status: 'completed', code: 'print(1)',
          outputs: [{ type: 'logs', logs: '1' }], files: [], produced_files: [], duration_ms: 900, created_at: AT, withheld: false }] });
      if (url.includes('/runs/run-child')) return jsonResponse({ run_id: 'run-child', status: 'succeeded', wait_reason: null,
        wait_id: null, wait_revision: null, proposal_id: null, agent_ref: CHILD, child_refs: [], output_refs: [], version: 2,
        has_debate: false, has_sandbox: true });
      return undefined;
    });
    render(<WithDirectory><AgentThreadView conversationId="conv-1" threadId="asg-1" devUser={MANAGER} onOpenThread={vi.fn()}
      onOpenConversation={vi.fn()} /></WithDirectory>);
    const result = (await screen.findAllByTestId('thread-item'))[0];
    expect(screen.queryByRole('region', { name: /Chạy code trong sandbox/ })).toBeNull();
    expect(within(result).getByText('So lieu kho a on dinh')).toBeInTheDocument();
    expect(within(result).queryByRole('button', { name: '1 nguồn' })).toBeNull();
    expect(within(result).queryByText(/kho-quy-dinh/)).toBeNull();
  });
});
