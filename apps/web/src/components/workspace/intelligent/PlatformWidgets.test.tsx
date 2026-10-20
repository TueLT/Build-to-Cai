import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ActionWidget, OverviewWidget } from './PlatformWidgets';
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
    const duplicate = { notification_id: 'n1', kind: 'access.requested', target_ref: 'conv-1', sequence: 1,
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
    const note = { notification_id: 'n1', kind: 'agent.message', target_ref: 'conv-1', sequence: 1,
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
