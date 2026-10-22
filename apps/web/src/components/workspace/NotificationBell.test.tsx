import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { NotificationBell, notificationKindKey } from './NotificationBell';
import type { NotificationView } from '../../api/client';

const notification = (kind: string, overrides: Partial<NotificationView> = {}): NotificationView => ({
  notification_id: `ntf-${kind}`, kind, category: 'approvals', summary: `Tóm tắt ${kind}`, target_ref: `target-${kind}`, sequence: 1, read_at: null,
  created_at: new Date(Date.now() - 3 * 3600 * 1000).toISOString(),
  ...overrides,
});

/** Số chưa đọc server trả (Spec 096): ở test lấy đúng số mục chưa đọc của danh sách. */
const unreadOf = (items: NotificationView[]) => items.filter((item) => !item.read_at).length;

const NOTIFICATIONS = [
  notification('task.assigned'),
  notification('task.cancelled'),
  notification('routine.alert', { read_at: new Date().toISOString() }),
  notification('request.failed'),
  notification('approval.requested'),
  notification('something.new'),
];

function renderBell(onOpen = vi.fn()) {
  render(
    <NotificationBell notifications={NOTIFICATIONS} unreadCount={unreadOf(NOTIFICATIONS)} notificationsLoading={false}
      notificationsError={null} onReloadNotifications={vi.fn()} onOpenNotificationTarget={onOpen} />
  );
  fireEvent.click(screen.getByRole('button', { name: 'Thông báo' }));
  return { onOpen };
}

describe('NotificationBell', () => {
  it('hiển thị đúng nhãn theo kind, kind lạ dùng nhãn chung', () => {
    renderBell();
    const panel = screen.getByRole('dialog', { name: 'Thông báo' });
    const label = (kind: string) => within(panel).getAllByRole('button').find((item) => item.getAttribute('data-kind') === kind)!;
    expect(label('task.assigned')).toHaveTextContent('Được giao việc');
    expect(label('task.cancelled')).toHaveTextContent('Việc đã bị hủy');
    expect(label('routine.alert')).toHaveTextContent('Routine có kết quả');
    expect(label('request.failed')).toHaveTextContent('Yêu cầu không hoàn tất');
    expect(label('approval.requested')).toHaveTextContent('Yêu cầu phê duyệt');
    expect(label('something.new')).toHaveTextContent('Thông báo');
    expect(notificationKindKey('request.failed')).toBe('notifications.kinds.request_failed');
    expect(notificationKindKey('org.usage.cap_reached')).toBe('notifications.kinds.org_usage_cap_reached');
    expect(notificationKindKey('org.usage.warning')).toBe('notifications.kinds.org_usage_warning');
  });

  it('thông báo mới nhất đứng đầu danh sách (API trả theo sequence tăng dần) và có nhãn cho yêu cầu sửa Template', () => {
    const items = [notification('task.assigned', { sequence: 1 }), notification('approval.requested', { sequence: 2 }),
      notification('template_change.requested', { sequence: 3 }), notification('template_change.decided', { sequence: 4 })];
    render(
      <NotificationBell notifications={items} unreadCount={unreadOf(items)} notificationsLoading={false} notificationsError={null}
        onReloadNotifications={vi.fn()} onOpenNotificationTarget={vi.fn()} />
    );
    fireEvent.click(screen.getByRole('button', { name: 'Thông báo' }));
    const rows = within(screen.getByRole('dialog', { name: 'Thông báo' })).getAllByRole('button').filter((item) => item.hasAttribute('data-kind'));
    expect(rows.map((row) => row.getAttribute('data-kind'))).toEqual([
      'template_change.decided', 'template_change.requested', 'approval.requested', 'task.assigned']);
    expect(rows[0]).toHaveTextContent('Kết quả yêu cầu sửa Template');
    expect(rows[1]).toHaveTextContent('Yêu cầu sửa Template chờ duyệt');
  });

  it('Spec 097: tóm tắt có markdown hiện chữ thường một dòng', () => {
    render(
      <NotificationBell notifications={[notification('agent.message', { summary: '**Xe 51A** cần `bảo dưỡng`:\n- lốp' })]}
        unreadCount={1} notificationsLoading={false} notificationsError={null} onReloadNotifications={vi.fn()} onOpenNotificationTarget={vi.fn()} />
    );
    fireEvent.click(screen.getByRole('button', { name: 'Thông báo' }));
    const panel = screen.getByRole('dialog', { name: 'Thông báo' });
    expect(within(panel).getByText('Xe 51A cần bảo dưỡng: lốp')).toHaveAttribute('title', 'Xe 51A cần bảo dưỡng: lốp');
    expect(panel.textContent).not.toMatch(/\*\*|`/);
  });

  it('không hiện id đích, số thứ tự và nút tải lại', () => {
    renderBell();
    const panel = screen.getByRole('dialog', { name: 'Thông báo' });
    expect(within(panel).queryByText('target-task.assigned')).toBeNull();
    expect(within(panel).queryByText('#1')).toBeNull();
    expect(within(panel).queryByRole('button', { name: 'Tải lại' })).toBeNull();
  });

  it('bấm notification mở đích; header không đếm chưa đọc, dòng không có nút đánh dấu đã đọc riêng', () => {
    const { onOpen } = renderBell();
    const panel = screen.getByRole('dialog', { name: 'Thông báo' });
    expect(within(panel).queryByText(/chưa đọc/)).toBeNull();
    expect(within(panel).queryByRole('button', { name: 'Đánh dấu đã đọc' })).toBeNull();
    const failed = within(panel).getAllByRole('button').find((item) => item.getAttribute('data-kind') === 'request.failed')!;
    fireEvent.click(failed);
    expect(onOpen).toHaveBeenCalledWith(NOTIFICATIONS[3]);
  });

  it('footer: "Đọc tất cả" bên trái, "Xem tất cả công việc" bên phải; ẩn "Đọc tất cả" khi không còn chưa đọc', () => {
    const onMarkAll = vi.fn();
    const props = { notificationsLoading: false, notificationsError: null,
      onReloadNotifications: vi.fn(), onOpenNotificationTarget: vi.fn(), onMarkAllNotificationsRead: onMarkAll,
      onViewAllTasks: vi.fn() };
    const { unmount } = render(<NotificationBell {...props} notifications={NOTIFICATIONS} unreadCount={unreadOf(NOTIFICATIONS)} />);
    fireEvent.click(screen.getByRole('button', { name: 'Thông báo' }));
    const panel = screen.getByRole('dialog', { name: 'Thông báo' });
    const markAll = within(panel).getByRole('button', { name: 'Đọc tất cả' });
    const viewAll = within(panel).getByRole('button', { name: /Xem tất cả công việc/ });
    expect(markAll.compareDocumentPosition(viewAll) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    fireEvent.click(markAll);
    expect(onMarkAll).toHaveBeenCalledTimes(1);
    unmount();

    render(<NotificationBell {...props} notifications={[notification('routine.alert', { read_at: new Date().toISOString() })]}
      unreadCount={0} />);
    fireEvent.click(screen.getByRole('button', { name: 'Thông báo' }));
    expect(within(screen.getByRole('dialog', { name: 'Thông báo' })).queryByRole('button', { name: 'Đọc tất cả' })).toBeNull();
  });
});

describe('NotificationBell — chuông và footer', () => {
  const base = {
    notificationsLoading: false, notificationsError: null,
    onReloadNotifications: vi.fn(), onOpenNotificationTarget: vi.fn(),
  };

  it('nút chuông đọc kèm số chưa đọc của server (không đếm từ danh sách); badge quá 99 hiện "99+"', () => {
    const few = [notification('task.assigned')];
    render(<NotificationBell {...base} notifications={few} unreadCount={120} />);
    const bell = screen.getByRole('button', { name: 'Thông báo' });
    expect(bell).toHaveAccessibleDescription('120 chưa đọc');
    // Số vẽ bằng CSS (data-count) để không thành chữ của nút (WCAG 2.5.3).
    expect(bell.querySelector('.bell-count')).toHaveAttribute('data-count', '99+');
    expect(bell).not.toHaveTextContent('99');
  });

  it('dòng chưa đọc ghi "chưa đọc" trong tên; ticket mới có nhãn màu việc chờ xử lý', () => {
    render(<NotificationBell {...base} notifications={[notification('ticket.created'), notification('ticket.updated', { read_at: new Date().toISOString() })]}
      unreadCount={1} />);
    fireEvent.click(screen.getByRole('button', { name: 'Thông báo' }));
    const panel = screen.getByRole('dialog', { name: 'Thông báo' });
    expect(within(panel).getByRole('heading', { name: 'Thông báo' })).toBeInTheDocument();
    expect(within(panel).getByRole('button', { name: 'Ticket mới: Tóm tắt ticket.created, chưa đọc' })).toBeInTheDocument();
    expect(within(panel).getByRole('button', { name: 'Ticket có cập nhật: Tóm tắt ticket.updated' })).toBeInTheDocument();
    expect(within(panel).getByText('Ticket mới').className).toContain('--amber');
  });

  it('footer dùng nhãn truyền vào (admin: "Mở Tickets")', () => {
    const onViewAll = vi.fn();
    render(<NotificationBell {...base} notifications={NOTIFICATIONS} unreadCount={unreadOf(NOTIFICATIONS)} onViewAllTasks={onViewAll}
      viewAllLabel="Mở Tickets" />);
    fireEvent.click(screen.getByRole('button', { name: 'Thông báo' }));
    const panel = screen.getByRole('dialog', { name: 'Thông báo' });
    expect(within(panel).queryByRole('button', { name: /Xem tất cả công việc/ })).toBeNull();
    fireEvent.click(within(panel).getByRole('button', { name: /Mở Tickets/ }));
    expect(onViewAll).toHaveBeenCalledTimes(1);
  });
});

describe('NotificationBell — đang tải', () => {
  it('đang tải: danh sách mang aria-busy và skeleton dòng thông báo; tải xong thì thay bằng thông báo thật', () => {
    const props = {
      notificationsError: null, onReloadNotifications: vi.fn(),
      onOpenNotificationTarget: vi.fn(),
    };
    const { rerender } = render(<NotificationBell {...props} notifications={[]} unreadCount={0} notificationsLoading />);
    fireEvent.click(screen.getByRole('button', { name: 'Thông báo' }));
    const panel = screen.getByRole('dialog', { name: 'Thông báo' });
    const busy = panel.querySelector('[aria-busy="true"]')!;
    expect(busy).not.toBeNull();
    expect(busy.querySelectorAll('.skeleton').length).toBeGreaterThan(0);
    expect(within(panel).queryByText('Chưa có thông báo')).toBeNull();

    rerender(<NotificationBell {...props} notifications={NOTIFICATIONS} unreadCount={unreadOf(NOTIFICATIONS)} notificationsLoading={false} />);
    expect(panel.querySelector('[aria-busy="true"]')).toBeNull();
    expect(panel.querySelector('.skeleton')).toBeNull();
    expect(within(panel).getAllByRole('button').some((item) => item.getAttribute('data-kind') === 'task.assigned')).toBe(true);
  });
});

describe('NotificationBell — Spec 096', () => {
  const base = {
    notificationsLoading: false, notificationsError: null,
    onReloadNotifications: vi.fn(), onOpenNotificationTarget: vi.fn(),
  };

  it('mỗi mục có giờ tương đối, giờ đầy đủ khi rê chuột', () => {
    const createdAt = new Date(Date.now() - 3 * 3600 * 1000).toISOString();
    render(<NotificationBell {...base} notifications={[notification('approval.requested', { created_at: createdAt })]} unreadCount={1} />);
    fireEvent.click(screen.getByRole('button', { name: 'Thông báo' }));
    const time = screen.getByRole('dialog', { name: 'Thông báo' }).querySelector('time')!;
    expect(time).toHaveTextContent('3 giờ trước');
    expect(time.getAttribute('datetime')).toBe(createdAt);
    expect(time.getAttribute('title')).toBeTruthy();
  });

  it('báo App khi bảng mở/đóng; "Đọc tất cả" theo số của server', () => {
    const onOpenChange = vi.fn();
    const read = [notification('routine.alert', { read_at: new Date().toISOString() })];
    render(<NotificationBell {...base} notifications={read} unreadCount={2} onOpenChange={onOpenChange}
      onMarkAllNotificationsRead={vi.fn()} />);
    expect(onOpenChange).toHaveBeenLastCalledWith(false);
    fireEvent.click(screen.getByRole('button', { name: 'Thông báo' }));
    expect(onOpenChange).toHaveBeenLastCalledWith(true);
    // Danh sách đang hiện toàn mục đã đọc nhưng server còn đếm chưa đọc: vẫn có "Đọc tất cả".
    expect(within(screen.getByRole('dialog', { name: 'Thông báo' })).getByRole('button', { name: 'Đọc tất cả' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Đóng' }));
    expect(onOpenChange).toHaveBeenLastCalledWith(false);
  });
});
