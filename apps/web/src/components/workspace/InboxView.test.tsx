import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import type { ConversationView, NotificationView } from '../../api/client';
import { jsonResponse, stubFetch } from '../../test/apiStub';
import { MANAGER, WithDirectory, task } from '../../test/fixtures';
import { InboxView } from './InboxView';
import { attentionCount } from './intelligent/PlatformWidgets';

/** Spec 140 §6 (D10; AC-4): một chỗ cho việc chờ chính người xem, cùng tập với widget Trang chính; tab Đã xử lý 30 ngày. */
const NOW = new Date().toISOString();

function note(id: string, kind: string, target: string, overrides: Partial<NotificationView> = {}): NotificationView {
  return { notification_id: id, kind, category: 'approvals', target_ref: target, sequence: Number(id.slice(1)),
    summary: `Thông báo ${id}`, read_at: null, created_at: NOW, ...overrides };
}

const ASKING = { conversation_id: 'conv-1', target_agent_id: 'sample-orchestrator', created_at: NOW, version: 1,
  title: 'Kho nào?', waiting_reason: 'input', waiting_since: NOW } as ConversationView;

function renderInbox(unread: NotificationView[], history: NotificationView[] = []) {
  stubFetch((url) => (url.includes('/notifications') ? jsonResponse({ items: history, next_cursor: null }) : undefined));
  const handlers = { onOpenNotification: vi.fn(), onSelectTask: vi.fn(), onOpenConversation: vi.fn() };
  render(
    <MemoryRouter>
      <WithDirectory>
        <InboxView devUser={MANAGER} unread={unread} conversations={[ASKING]}
          tasks={[task({ task_id: 'task-1', status: 'open', assignee_ref: MANAGER })]}
          loading={false} error={null} onReload={vi.fn()} {...handlers} />
      </WithDirectory>
    </MemoryRouter>,
  );
  return handlers;
}

describe('InboxView', () => {
  it('nhóm theo loại (duyệt, trả lời, ticket, việc đang chờ), mỗi dòng mở đúng chỗ; thông báo thông tin không vào hộp', () => {
    const approval = note('n1', 'approval.requested', 'prp-1');
    const handlers = renderInbox([approval, note('n2', 'ticket.created', 'T-4', { category: 'tickets' }),
      note('n3', 'task.result', 'task-9', { category: 'task_results' })]);
    expect(screen.getByRole('tab', { name: 'Đang chờ (4)', selected: true })).toBeInTheDocument();
    const headings = screen.getAllByRole('heading', { level: 2 }).map((heading) => heading.textContent);
    expect(headings).toEqual(['Cần duyệt1', 'Chờ bạn trả lời1', 'Ticket cần xử lý1', 'Việc đang chờ1']);
    expect(screen.queryByText('Thông báo n3')).toBeNull();

    const approve = screen.getByRole('region', { name: /Cần duyệt/ });
    fireEvent.click(within(approve).getByRole('button', { name: /Thông báo n1/ }));
    expect(handlers.onOpenNotification).toHaveBeenCalledWith(approval);
    fireEvent.click(within(screen.getByRole('region', { name: /Chờ bạn trả lời/ })).getByRole('button'));
    expect(handlers.onOpenConversation).toHaveBeenCalledWith('conv-1');
  });

  it('không có gì chờ: câu trống; tab Đã xử lý chỉ có việc cần làm đã đọc trong 30 ngày', async () => {
    const old = new Date(Date.now() - 40 * 24 * 3600 * 1000).toISOString();
    render(
      <MemoryRouter>
        <WithDirectory>
          <InboxView devUser={MANAGER} unread={[]} conversations={[]} tasks={[]} loading={false} error={null}
            onReload={vi.fn()} onOpenNotification={vi.fn()} onSelectTask={vi.fn()} onOpenConversation={vi.fn()} />
        </WithDirectory>
      </MemoryRouter>,
    );
    expect(screen.getByText('Không có việc nào đang chờ bạn.')).toBeInTheDocument();
    stubFetch((url) => (url.includes('/notifications') ? jsonResponse({ items: [
      note('n5', 'approval.requested', 'prp-5', { read_at: NOW }),
      note('n6', 'approval.requested', 'prp-6', { read_at: old }),
      note('n7', 'task.result', 'task-7', { read_at: NOW }),
    ], next_cursor: null }) : undefined));
    fireEvent.click(screen.getByRole('tab', { name: 'Đã xử lý' }));
    const list = await screen.findByRole('list', { name: 'Đã xử lý' });
    expect(within(list).getAllByRole('listitem')).toHaveLength(1);
    expect(list).toHaveTextContent('Thông báo n5');
  });

  it('hội thoại chờ chính bạn duyệt: một dòng ở Cần duyệt (không lặp với thông báo cùng phiếu), mở thẳng phiếu duyệt', () => {
    stubFetch(() => undefined);
    const onOpenProposal = vi.fn();
    const approving = { ...ASKING, conversation_id: 'conv-2', waiting_reason: 'approval', waiting_proposal_id: 'prp-1' } as ConversationView;
    render(
      <MemoryRouter>
        <WithDirectory>
          <InboxView devUser={MANAGER} unread={[note('n1', 'approval.requested', 'prp-1')]} conversations={[approving]}
            tasks={[]} loading={false} error={null} onReload={vi.fn()} onOpenNotification={vi.fn()} onSelectTask={vi.fn()}
            onOpenConversation={vi.fn()} onOpenProposal={onOpenProposal} />
        </WithDirectory>
      </MemoryRouter>,
    );
    const approve = screen.getByRole('region', { name: /Cần duyệt/ });
    expect(within(approve).getAllByRole('listitem')).toHaveLength(1);
    expect(approve).toHaveTextContent('đang chờ bạn duyệt đề xuất');
    fireEvent.click(within(approve).getByRole('button'));
    expect(onOpenProposal).toHaveBeenCalledWith('prp-1');
    expect(attentionCount([note('n1', 'approval.requested', 'prp-1')], [approving])).toBe(1);
  });

  it('việc đang chờ của chính hội thoại đang hỏi không lặp thành dòng thứ hai', () => {
    stubFetch(() => undefined);
    render(
      <MemoryRouter>
        <WithDirectory>
          <InboxView devUser={MANAGER} unread={[]} conversations={[ASKING]} loading={false} error={null}
            tasks={[task({ task_id: 'task-2', status: 'waiting', conversation_id: 'conv-1', objective: 'Việc của hội thoại' }),
              task({ task_id: 'task-3', status: 'waiting', conversation_id: 'conv-9', objective: 'Việc khác' })]}
            onReload={vi.fn()} onOpenNotification={vi.fn()} onSelectTask={vi.fn()} onOpenConversation={vi.fn()} />
        </WithDirectory>
      </MemoryRouter>,
    );
    const waiting = screen.getByRole('region', { name: /Việc đang chờ/ });
    expect(within(waiting).getAllByRole('listitem')).toHaveLength(1);
    expect(waiting).toHaveTextContent('Việc khác');
  });

  it('số trên mục điều hướng: duyệt, hội thoại đang chờ, ticket; cùng hội thoại không đếm hai lần', () => {
    expect(attentionCount([note('n1', 'approval.requested', 'prp-1'), note('n2', 'room.question', 'conv-1'),
      note('n3', 'task.assigned', 'task-1')], [ASKING])).toBe(2);
  });
});
