import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { WithDirectory, MANAGER } from '../../test/fixtures';
import { jsonResponse, stubFetch } from '../../test/apiStub';
import { AgentThreadView } from './AgentThreadView';

/** Dữ liệu tổng hợp cho test trang trao đổi giữa agent (Spec 037); không phải dữ liệu thật. */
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
  updated_at: AT, objective: 'Doc so lieu kho a', with_state: 'done', with_ref: null, result_preview: 'So lieu kho a on dinh',
  items: [
    item('handoff', ORCH, 'Doc so lieu kho a', { to_agent_ref: CHILD }),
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

describe('AgentThreadView (Spec 037)', () => {
  it('bản ghi chỉ xem: banner "chỉ xem", không có khung soạn tin, mục theo thứ tự', async () => {
    renderThread();
    expect(await screen.findByRole('heading', { name: 'Điều phối mẫu → stock-analyst' })).toBeInTheDocument();
    expect(screen.getByRole('note')).toHaveTextContent('Trao đổi giữa agent — chỉ xem');
    expect(screen.queryByRole('textbox')).toBeNull();
    expect(screen.queryByRole('button', { name: /Gửi/ })).toBeNull();
    const log = screen.getByRole('log', { name: 'Trao đổi giữa agent' });
    expect(within(log).getAllByTestId('thread-item').map((node) => node.getAttribute('data-kind'))).toEqual(
      ['handoff', 'delegation', 'question', 'reply', 'result']);
    expect(within(log).getByText('Điều phối mẫu giao việc cho stock-analyst')).toBeInTheDocument();
    expect(within(log).getByText('stock-analyst hỏi')).toBeInTheDocument();
    expect(within(log).getByText('Kết quả của stock-analyst')).toBeInTheDocument();
    expect(screen.getByTestId('thread-status')).toHaveTextContent('xong');
    expect(screen.getByTestId('thread-holder')).toHaveTextContent('xong');
  });

  it('mở trao đổi con và quay về hội thoại chính (câu hỏi được trả lời ở đó)', async () => {
    const { onOpenThread, onOpenConversation } = renderThread();
    const delegation = (await screen.findAllByTestId('thread-item'))[1];
    fireEvent.click(within(delegation).getByRole('button', { name: 'Xem trao đổi →' }));
    expect(onOpenThread).toHaveBeenCalledWith('conv-1', 'asg-2');
    fireEvent.click(screen.getAllByRole('button', { name: 'ở hội thoại chính' })[0]);
    expect(onOpenConversation).toHaveBeenCalledWith('conv-1');
    fireEvent.click(screen.getByRole('button', { name: /Về hội thoại chính/ }));
    expect(onOpenConversation).toHaveBeenCalledTimes(2);
  });
});
