import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ActionWidget, OverviewWidget, todoNotifications } from './PlatformWidgets';
import type { NotificationView } from '../../../api/client';
import { MANAGER, REVIEWER, task } from '../../../test/fixtures';

describe('ActionWidget "Cần bạn xử lý"', () => {
  it('việc giao cho mình còn chờ nhận hiện "Chờ bạn nhận"; không có gì thì báo trống', () => {
    const open = task({ task_id: 'task-1', objective: 'Kiểm tra kho A', status: 'open', assignee_ref: MANAGER });
    const { rerender } = render(
      <ActionWidget size="m" unread={[]} waiting={[open]} humanize={(text) => text} refLabel={(ref) => ref}
        onOpenNotification={vi.fn()} onSelectTask={vi.fn()} />
    );
    expect(screen.getByText('Kiểm tra kho A')).toBeInTheDocument();
    expect(screen.getByText(/Chờ bạn nhận/)).toBeInTheDocument();

    const waiting = task({ task_id: 'task-2', objective: 'Đối soát', status: 'waiting', assignee_ref: REVIEWER });
    rerender(
      <ActionWidget size="m" unread={[]} waiting={[waiting]} humanize={(text) => text} refLabel={() => 'Chuyên viên'}
        onOpenNotification={vi.fn()} onSelectTask={vi.fn()} />
    );
    expect(screen.getByText(/Chuyên viên/)).toBeInTheDocument();
    expect(screen.queryByText(/Chờ bạn nhận/)).not.toBeInTheDocument();

    rerender(
      <ActionWidget size="m" unread={[]} waiting={[]} humanize={(text) => text} refLabel={(ref) => ref}
        onOpenNotification={vi.fn()} onSelectTask={vi.fn()} />
    );
    expect(screen.getByText('Không có việc nào đang chờ bạn.')).toBeInTheDocument();
  });

  it('hội thoại có agent chờ mình: nhóm "Chờ bạn trả lời", mở đúng hội thoại; không lặp thông báo chờ quyền của nó', () => {
    const onOpenConversation = vi.fn();
    const asking = [{ conversation_id: 'conv-1', target_agent_id: 'agent-a', created_at: '2026-10-14T00:00:00Z', version: 1,
      title: 'Báo cáo tuần', waiting_reason: 'access' as const, waiting_since: '2026-10-14T01:00:00Z' }];
    const duplicate = { notification_id: 'n1', kind: 'access.requested', category: 'approvals' as const, target_ref: 'conv-1', sequence: 1,
      summary: 'Agent đang chờ xử lý quyền truy cập.', created_at: '2026-10-14T01:00:00Z', read_at: null };
    render(
      <ActionWidget size="m" unread={[duplicate]} waiting={[]} asking={asking} humanize={(text) => text} refLabel={() => 'A01'}
        onOpenNotification={vi.fn()} onSelectTask={vi.fn()} onOpenConversation={onOpenConversation} />
    );
    expect(screen.getByText(/A01 đang chờ cấp quyền để làm tiếp/)).toBeInTheDocument();
    expect(screen.queryByText('Agent đang chờ xử lý quyền truy cập.')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Mở chat' }));
    expect(onOpenConversation).toHaveBeenCalledWith('conv-1');
  });

  it('Spec 097: thông báo và việc chờ hiện chữ thường, tooltip là chữ đầy đủ không markdown', () => {
    // Spec 096: chỉ thông báo có việc đi kèm vào widget, nên mẫu markdown đặt ở thông báo duyệt.
    const note = { notification_id: 'n1', kind: 'approval.requested', category: 'approvals' as const, target_ref: 'prp-1', sequence: 1,
      summary: '**Xe 51A** cần `bảo dưỡng`:\n- lốp\n- phanh [xem](cai:ticket/3)', created_at: '2026-10-14T01:00:00Z',
      read_at: null };
    const waiting = task({ task_id: 'task-1', objective: '## Kiểm tra **kho A**', status: 'open', assignee_ref: MANAGER });
    render(
      <ActionWidget size="m" unread={[note]} waiting={[waiting]} humanize={(text) => text} refLabel={(ref) => ref}
        onOpenNotification={vi.fn()} onSelectTask={vi.fn()} />
    );
    expect(screen.getByTitle('Xe 51A cần bảo dưỡng: lốp phanh xem')).toHaveTextContent(/^Xe 51A cần bảo dưỡng: lốp phanh xem$/);
    expect(screen.getByTitle('Kiểm tra kho A')).toHaveTextContent(/^Kiểm tra kho A · Chờ bạn nhận$/);
  });
});

const note = (id: string, kind: string, target: string, overrides: Partial<NotificationView> = {}): NotificationView => ({
  notification_id: id, kind, category: 'approvals', target_ref: target, sequence: Number(id.replace(/\D/g, '')) || 1, summary: `Tóm tắt ${id}`,
  created_at: '2026-10-14T01:00:00Z', read_at: null, ...overrides,
});

describe('"Cần bạn xử lý" — Spec 096 §3', () => {
  it('chỉ thông báo là việc: duyệt, ticket mới, câu hỏi/chờ quyền; bỏ task.assigned và thông báo thông tin', () => {
    const kept = todoNotifications([
      note('n1', 'approval.requested', 'prp-1'), note('n2', 'task.assigned', 'task-1'), note('n3', 'ticket.created', 'T-4'),
      note('n4', 'agent.message', 'conv-9'), note('n5', 'request.failed', 'conv-9'), note('n6', 'room.question', 'conv-room'),
      note('n7', 'ticket.updated', 'T-4'), note('n8', 'task.result', 'task-1'),
    ]);
    expect(kept.map((item) => item.notification_id)).toEqual(['n6', 'n3', 'n1']);
  });

  it('mỗi đích một dòng (mới nhất); đã có dòng hội thoại thì không lặp; đã đọc thì không vào', () => {
    const kept = todoNotifications([
      note('n1', 'approval.requested', 'prp-1'), note('n2', 'approval.requested', 'prp-1'),
      note('n3', 'room.question', 'conv-1'), note('n4', 'access.requested', 'conv-2'), note('n5', 'room.question', 'conv-2'),
      note('n6', 'ticket.created', 'T-1', { read_at: '2026-10-14T02:00:00Z' }),
    ], new Set(['answer:conv-1']));
    expect(kept.map((item) => item.notification_id)).toEqual(['n5', 'n2']);
  });

  it('ticket mới có nhóm riêng; thông báo thông tin không thành dòng', () => {
    render(
      <ActionWidget size="l" unread={[note('n1', 'ticket.created', 'T-2'), note('n2', 'agent.message', 'conv-1'),
        note('n3', 'task.assigned', 'task-1')]} waiting={[]} humanize={(text) => text} refLabel={(ref) => ref}
        onOpenNotification={vi.fn()} onSelectTask={vi.fn()} />
    );
    expect(screen.getByText('Ticket cần xử lý')).toBeInTheDocument();
    expect(screen.getByText('Tóm tắt n1')).toBeInTheDocument();
    expect(screen.queryByText('Tóm tắt n2')).not.toBeInTheDocument();
    expect(screen.queryByText('Tóm tắt n3')).not.toBeInTheDocument();
  });
});

describe('OverviewWidget "Tổng quan công việc"', () => {
  it('có thẻ "Chờ nhận": các thẻ cộng lại khớp tổng', () => {
    const tasks = [
      task({ task_id: 't1', status: 'open' }), task({ task_id: 't2', status: 'open' }),
      task({ task_id: 't3', status: 'completed' }),
    ];
    render(<OverviewWidget size="m" tasks={tasks} refLabel={(ref) => ref} />);
    expect(screen.getByText('Chờ nhận').nextElementSibling).toHaveTextContent('2');
    expect(screen.getByText('Hoàn tất').nextElementSibling).toHaveTextContent('1');
  });
});
