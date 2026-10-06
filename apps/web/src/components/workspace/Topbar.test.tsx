import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { Topbar, notificationKindKey } from './Topbar';
import type { NotificationView } from '../../api/client';

const notification = (kind: string, overrides: Partial<NotificationView> = {}): NotificationView => ({
  notification_id: `ntf-${kind}`, kind, summary: `Tóm tắt ${kind}`, target_ref: `target-${kind}`, sequence: 1, read_at: null,
  ...overrides,
});

const NOTIFICATIONS = [
  notification('task.assigned'),
  notification('task.cancelled'),
  notification('routine.alert', { read_at: new Date().toISOString() }),
  notification('request.failed'),
  notification('approval.requested'),
  notification('something.new'),
];

function renderTopbar(onOpen = vi.fn(), onMarkRead = vi.fn()) {
  render(
    <Topbar currentPage="tasks" theme="light" onToggleTheme={vi.fn()} onToggleSidebar={vi.fn()} isInspectorOpen={false}
      onToggleInspector={vi.fn()} notifications={NOTIFICATIONS} notificationsLoading={false} notificationsError={null}
      onReloadNotifications={vi.fn()} onMarkNotificationRead={onMarkRead} onOpenNotificationTarget={onOpen} />
  );
  fireEvent.click(screen.getByRole('button', { name: 'Thông báo' }));
  return { onOpen, onMarkRead };
}

describe('Topbar notifications', () => {
  it('hiển thị đúng nhãn theo kind, kind lạ dùng nhãn chung', () => {
    renderTopbar();
    const panel = screen.getByRole('dialog', { name: 'Thông báo' });
    const label = (kind: string) => within(panel).getAllByRole('button').find((item) => item.getAttribute('data-kind') === kind)!;
    expect(label('task.assigned')).toHaveTextContent('Được giao việc');
    expect(label('task.cancelled')).toHaveTextContent('Việc đã bị hủy');
    expect(label('routine.alert')).toHaveTextContent('Routine có kết quả');
    expect(label('request.failed')).toHaveTextContent('Yêu cầu không hoàn tất');
    expect(label('approval.requested')).toHaveTextContent('Yêu cầu phê duyệt');
    expect(label('something.new')).toHaveTextContent('Thông báo');
    expect(within(panel).getByText('5 chưa đọc')).toBeInTheDocument();
    expect(within(panel).getByText('1 yêu cầu phê duyệt chưa đọc')).toBeInTheDocument();
    expect(notificationKindKey('request.failed')).toBe('notifications.kinds.request_failed');
  });

  it('thông báo mới nhất đứng đầu danh sách (API trả theo sequence tăng dần) và có nhãn cho yêu cầu sửa Template', () => {
    const items = [notification('task.assigned', { sequence: 1 }), notification('approval.requested', { sequence: 2 }),
      notification('template_change.requested', { sequence: 3 }), notification('template_change.decided', { sequence: 4 })];
    render(
      <Topbar currentPage="tasks" theme="light" onToggleTheme={vi.fn()} onToggleSidebar={vi.fn()} isInspectorOpen={false}
        onToggleInspector={vi.fn()} notifications={items} notificationsLoading={false} notificationsError={null}
        onReloadNotifications={vi.fn()} onMarkNotificationRead={vi.fn()} onOpenNotificationTarget={vi.fn()} />
    );
    fireEvent.click(screen.getByRole('button', { name: 'Thông báo' }));
    const rows = within(screen.getByRole('dialog', { name: 'Thông báo' })).getAllByRole('button').filter((item) => item.hasAttribute('data-kind'));
    expect(rows.map((row) => row.getAttribute('data-kind'))).toEqual([
      'template_change.decided', 'template_change.requested', 'approval.requested', 'task.assigned']);
    expect(rows[0]).toHaveTextContent('Kết quả yêu cầu sửa Template');
    expect(rows[1]).toHaveTextContent('Yêu cầu sửa Template chờ duyệt');
  });

  it('không hiện id đích, số thứ tự và nút tải lại', () => {
    renderTopbar();
    const panel = screen.getByRole('dialog', { name: 'Thông báo' });
    expect(within(panel).queryByText('target-task.assigned')).toBeNull();
    expect(within(panel).queryByText('#1')).toBeNull();
    expect(within(panel).queryByRole('button', { name: 'Tải lại' })).toBeNull();
  });

  it('bấm notification mở đích; đánh dấu đã đọc không mở đích', () => {
    const { onOpen, onMarkRead } = renderTopbar();
    const panel = screen.getByRole('dialog', { name: 'Thông báo' });
    const failed = within(panel).getAllByRole('button').find((item) => item.getAttribute('data-kind') === 'request.failed')!;
    fireEvent.click(within(failed).getByRole('button', { name: 'Đánh dấu đã đọc' }));
    expect(onMarkRead).toHaveBeenCalledWith('ntf-request.failed');
    expect(onOpen).not.toHaveBeenCalled();
    fireEvent.click(failed);
    expect(onOpen).toHaveBeenCalledWith(NOTIFICATIONS[3]);
  });
});
