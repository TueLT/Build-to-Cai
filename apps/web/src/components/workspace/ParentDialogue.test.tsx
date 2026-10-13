import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { WithDirectory, MANAGER } from '../../test/fixtures';
import { jsonResponse, stubFetch } from '../../test/apiStub';
import { AgentThreadView } from './AgentThreadView';

/** Dữ liệu tổng hợp cho test trao đổi con ↔ cha (Spec 055 §5); không phải dữ liệu thật. */
const ORCH = 'sample-orchestrator';
const CHILD = 'stock-analyst';
const AT = '2026-10-04T00:00:00Z';

function item(kind: string, author: string, text: string, extra: Record<string, unknown> = {}) {
  return { item_id: `${kind}-1`, kind, author_ref: author, text, created_at: AT, message_id: null, source_refs: [],
    attachments: [], in_main_conversation: false, to_agent_ref: null, sub_thread_id: null, task_id: null,
    failure_code: null, ...extra };
}

const THREAD = {
  thread_id: 'asg-2', conversation_id: 'conv-1', parent_thread_id: null, depth: 0, root_run_id: 'run-1',
  request_id: 'req-1', parent_run_id: 'run-1', child_run_id: 'run-child', from_agent_ref: ORCH, to_agent_ref: CHILD,
  objective_preview: 'Doc so lieu kho a', status: 'waiting_parent', wait_reason: null, message_count: 2,
  created_at: AT, updated_at: AT, objective: 'Doc so lieu kho a', with_state: 'parent_answer', with_ref: ORCH,
  result_preview: null, reference_assignment_ids: ['asg-1'],
  items: [
    item('handoff', ORCH, 'Doc so lieu kho a', { to_agent_ref: CHILD }),
    item('ask_parent', CHILD, 'Xet kho nao?', { to_agent_ref: ORCH }),
    item('answer_child', ORCH, 'Chi kho a', { to_agent_ref: CHILD }),
  ],
};

describe('Trao đổi con ↔ cha (Spec 055 §5)', () => {
  it('hiện câu con hỏi cha, câu cha trả lời, trạng thái "đang hỏi" và "tiếp nối việc trước"', async () => {
    stubFetch((url) => (url.includes('/conversations/conv-1/threads/asg-2') ? jsonResponse(THREAD) : undefined));
    render(
      <WithDirectory>
        <AgentThreadView conversationId="conv-1" threadId="asg-2" devUser={MANAGER} onOpenThread={() => {}}
          onOpenConversation={() => {}} />
      </WithDirectory>
    );
    // Spec 055 §3: route trao đổi hiện khung việc toàn trang.
    const log = await screen.findByRole('log', { name: 'Diễn biến của việc' });
    const dialogue = within(log).getAllByTestId('parent-dialogue');
    expect(dialogue.map((node) => node.getAttribute('data-kind'))).toEqual(['ask_parent', 'answer_child']);
    expect(dialogue[0]).toHaveAccessibleName('Phân tích mẫu → @Điều phối mẫu hỏi');
    expect(dialogue[0]).toHaveTextContent('Xet kho nao?');
    expect(dialogue[1]).toHaveAccessibleName('Điều phối mẫu → @Phân tích mẫu trả lời');
    // Trạng thái nằm ở dòng "Trạng thái" của khung luồng (đồng hồ tĩnh — agent đang chờ cha, không vòng quay).
    expect(screen.getByTestId('task-status')).toHaveTextContent('Phân tích mẫu đang hỏi Điều phối mẫu');
    expect(screen.getByTestId('task-status').querySelector('.working-dot')).toBeNull();
    expect(screen.getByTestId('continues-previous')).toHaveTextContent('tiếp nối việc trước');
  });
});
