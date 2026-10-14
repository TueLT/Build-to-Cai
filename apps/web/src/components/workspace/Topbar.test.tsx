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

function renderTopbar(onOpen = vi.fn()) {
  render(
    <Topbar currentPage="tasks" theme="light" onToggleTheme={vi.fn()} onToggleSidebar={vi.fn()} isInspectorOpen={false}
      onToggleInspector={vi.fn()} notifications={NOTIFICATIONS} notificationsLoading={false} notificationsError={null}
      onReloadNotifications={vi.fn()} onOpenNotificationTarget={onOpen} />
  );
  fireEvent.click(screen.getByRole('button', { name: 'Thông báo' }));
  return { onOpen };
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
    expect(notificationKindKey('request.failed')).toBe('notifications.kinds.request_failed');
  });

  it('thông báo mới nhất đứng đầu danh sách (API trả theo sequence tăng dần) và có nhãn cho yêu cầu sửa Template', () => {
    const items = [notification('task.assigned', { sequence: 1 }), notification('approval.requested', { sequence: 2 }),
      notification('template_change.requested', { sequence: 3 }), notification('template_change.decided', { sequence: 4 })];
    render(
      <Topbar currentPage="tasks" theme="light" onToggleTheme={vi.fn()} onToggleSidebar={vi.fn()} isInspectorOpen={false}
        onToggleInspector={vi.fn()} notifications={items} notificationsLoading={false} notificationsError={null}
        onReloadNotifications={vi.fn()} onOpenNotificationTarget={vi.fn()} />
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

  it('bấm notification mở đích; header không đếm chưa đọc, dòng không có nút đánh dấu đã đọc riêng', () => {
    const { onOpen } = renderTopbar();
    const panel = screen.getByRole('dialog', { name: 'Thông báo' });
    expect(within(panel).queryByText(/chưa đọc/)).toBeNull();
    expect(within(panel).queryByRole('button', { name: 'Đánh dấu đã đọc' })).toBeNull();
    const failed = within(panel).getAllByRole('button').find((item) => item.getAttribute('data-kind') === 'request.failed')!;
    fireEvent.click(failed);
    expect(onOpen).toHaveBeenCalledWith(NOTIFICATIONS[3]);
  });

  it('footer: "Đọc tất cả" bên trái, "Xem tất cả công việc" bên phải; ẩn "Đọc tất cả" khi không còn chưa đọc', () => {
    const onMarkAll = vi.fn();
    const props = { currentPage: 'tasks' as const, theme: 'light' as const, onToggleTheme: vi.fn(), onToggleSidebar: vi.fn(),
      isInspectorOpen: false, onToggleInspector: vi.fn(), notificationsLoading: false, notificationsError: null,
      onReloadNotifications: vi.fn(), onOpenNotificationTarget: vi.fn(), onMarkAllNotificationsRead: onMarkAll,
      onViewAllTasks: vi.fn() };
    const { unmount } = render(<Topbar {...props} notifications={NOTIFICATIONS} />);
    fireEvent.click(screen.getByRole('button', { name: 'Thông báo' }));
    const panel = screen.getByRole('dialog', { name: 'Thông báo' });
    const markAll = within(panel).getByRole('button', { name: 'Đọc tất cả' });
    const viewAll = within(panel).getByRole('button', { name: /Xem tất cả công việc/ });
    expect(markAll.compareDocumentPosition(viewAll) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    fireEvent.click(markAll);
    expect(onMarkAll).toHaveBeenCalledTimes(1);
    unmount();

    render(<Topbar {...props} notifications={[notification('routine.alert', { read_at: new Date().toISOString() })]} />);
    fireEvent.click(screen.getByRole('button', { name: 'Thông báo' }));
    expect(within(screen.getByRole('dialog', { name: 'Thông báo' })).queryByRole('button', { name: 'Đọc tất cả' })).toBeNull();
  });
});

describe('Topbar notifications — chuông và footer', () => {
  const base = {
    currentPage: 'tasks' as const, theme: 'light' as const, onToggleTheme: vi.fn(), onToggleSidebar: vi.fn(),
    isInspectorOpen: false, onToggleInspector: vi.fn(), notificationsLoading: false, notificationsError: null,
    onReloadNotifications: vi.fn(), onOpenNotificationTarget: vi.fn(),
  };

  it('nút chuông đọc kèm số chưa đọc; badge quá 99 hiện "99+"', () => {
    const many = Array.from({ length: 120 }, (_, index) => notification(`task.assigned`, { notification_id: `n${index}`, sequence: index }));
    render(<Topbar {...base} notifications={many} />);
    const bell = screen.getByRole('button', { name: 'Thông báo' });
    expect(bell).toHaveAccessibleDescription('120 chưa đọc');
    expect(bell).toHaveTextContent('99+');
  });

  it('dòng chưa đọc ghi "chưa đọc" trong tên; ticket mới có nhãn màu việc chờ xử lý', () => {
    render(<Topbar {...base} notifications={[notification('ticket.created'), notification('ticket.updated', { read_at: new Date().toISOString() })]} />);
    fireEvent.click(screen.getByRole('button', { name: 'Thông báo' }));
    const panel = screen.getByRole('dialog', { name: 'Thông báo' });
    expect(within(panel).getByRole('heading', { name: 'Thông báo' })).toBeInTheDocument();
    expect(within(panel).getByRole('button', { name: 'Ticket mới: Tóm tắt ticket.created, chưa đọc' })).toBeInTheDocument();
    expect(within(panel).getByRole('button', { name: 'Ticket có cập nhật: Tóm tắt ticket.updated' })).toBeInTheDocument();
    expect(within(panel).getByText('Ticket mới').className).toContain('--amber');
  });

  it('footer dùng nhãn truyền vào (admin: "Mở Tickets")', () => {
    const onViewAll = vi.fn();
    render(<Topbar {...base} notifications={NOTIFICATIONS} onViewAllTasks={onViewAll} viewAllLabel="Mở Tickets" />);
    fireEvent.click(screen.getByRole('button', { name: 'Thông báo' }));
    const panel = screen.getByRole('dialog', { name: 'Thông báo' });
    expect(within(panel).queryByRole('button', { name: /Xem tất cả công việc/ })).toBeNull();
    fireEvent.click(within(panel).getByRole('button', { name: /Mở Tickets/ }));
    expect(onViewAll).toHaveBeenCalledTimes(1);
  });
});

describe('Topbar notifications — đang tải', () => {
  it('đang tải: danh sách mang aria-busy và skeleton dòng thông báo; tải xong thì thay bằng thông báo thật', () => {
    const props = {
      currentPage: 'tasks' as const, theme: 'light' as const, onToggleTheme: vi.fn(), onToggleSidebar: vi.fn(),
      isInspectorOpen: false, onToggleInspector: vi.fn(), notificationsError: null, onReloadNotifications: vi.fn(),
      onOpenNotificationTarget: vi.fn(),
    };
    const { rerender } = render(<Topbar {...props} notifications={[]} notificationsLoading />);
    fireEvent.click(screen.getByRole('button', { name: 'Thông báo' }));
    const panel = screen.getByRole('dialog', { name: 'Thông báo' });
    const busy = panel.querySelector('[aria-busy="true"]')!;
    expect(busy).not.toBeNull();
    expect(busy.querySelectorAll('.skeleton').length).toBeGreaterThan(0);
    expect(within(panel).queryByText('Chưa có thông báo')).toBeNull();

    rerender(<Topbar {...props} notifications={NOTIFICATIONS} notificationsLoading={false} />);
    expect(panel.querySelector('[aria-busy="true"]')).toBeNull();
    expect(panel.querySelector('.skeleton')).toBeNull();
    expect(within(panel).getAllByRole('button').some((item) => item.getAttribute('data-kind') === 'task.assigned')).toBe(true);
  });
});
