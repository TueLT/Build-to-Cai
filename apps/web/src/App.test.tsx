import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import App from './App';
import { HEALTH_OK, errorResponse, jsonResponse, stubFetch } from './test/apiStub';
import { SESSION_STORAGE_KEY } from './auth/session';

const TASKS = {
  items: [
    {
      task_id: 'task-001',
      objective: 'Chuyển việc cho nhân sự theo báo cáo tuần',
      status: 'open',
      requester_ref: 'user-van-hanh',
      assignee_ref: 'user-nhan-luc',
      conversation_id: null,
      source_task_id: null,
      result_ref: null,
      version: 0,
    },
    {
      task_id: 'task-002',
      objective: 'Tổng hợp số liệu tài xế không hoạt động',
      status: 'completed',
      requester_ref: 'user-van-hanh',
      assignee_ref: 'agent-coordinator',
      version: 3,
    },
  ],
};

const NOTIFICATIONS = {
  items: [
    {
      notification_id: 'ntf-1',
      sequence: 1,
      kind: 'task.assigned',
      target_ref: 'task-001',
      summary: 'Bạn được giao một việc mới',
      read_at: null,
    },
  ],
};

/** TaskDetailView theo contract: task + canonical_payload + source_refs. */
const TASK_DETAIL = {
  task: TASKS.items[0],
  canonical_payload: null,
  source_refs: [],
  proposal_id: 'proposal-1',
  proposal_revision: 1,
};

/** Route mặc định: health ok, tasks/notifications trả payload thật theo contract. */
function defaultRoutes(url: string): Response | undefined {
  if (url.includes('/api/v1/conversations')) return jsonResponse({ items: [], next_cursor: null });
  if (url.endsWith('/api/health')) return jsonResponse(HEALTH_OK);
  // Kiểm /detail trước: URL cũng chứa '/api/v1/tasks'.
  if (url.includes('/api/v1/tasks') && url.includes('/detail')) return jsonResponse(TASK_DETAIL);
  if (url.includes('/api/v1/tasks')) return jsonResponse(TASKS);
  if (url.includes('/api/v1/notifications')) return jsonResponse(NOTIFICATIONS);
  return undefined;
}

function openTasksPage() {
  fireEvent.click(screen.getByRole('button', { name: /Nhiệm vụ \/ Công việc/ }));
}

/**
 * Các test dưới đây kiểm workspace, nên seed sẵn phiên để không dừng ở màn đăng nhập.
 * Gate đăng nhập được kiểm riêng trong describe "Gate đăng nhập".
 */
beforeEach(() => {
  window.localStorage.clear();
  window.localStorage.setItem(SESSION_STORAGE_KEY, 'user-van-hanh');
});

describe('Danh sách task lấy từ API', () => {
  it('hiển thị task thật từ payload GET /api/v1/tasks', async () => {
    const stub = stubFetch(defaultRoutes);
    render(<App />);

    expect(await screen.findByText('Chuyển việc cho nhân sự theo báo cáo tuần')).toBeVisible();

    openTasksPage();
    expect(await screen.findByText('Tổng hợp số liệu tài xế không hoạt động')).toBeVisible();
    expect(screen.getAllByText('task-001').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Hoàn tất').length).toBeGreaterThan(0);

    const taskCall = stub.callsTo('/api/v1/tasks')[0];
    expect(taskCall.method).toBe('GET');
    expect(taskCall.headers['X-Dev-User']).toBe('user-van-hanh');
  });

  it('đổi danh tính thì gọi lại API bằng X-Dev-User mới', async () => {
    const stub = stubFetch(defaultRoutes);
    render(<App />);
    await screen.findByText('Chuyển việc cho nhân sự theo báo cáo tuần');

    fireEvent.click(screen.getByRole('button', { name: 'Chuyển nhân vật' }));
    fireEvent.click(await screen.findByText('Trưởng phòng nhân lực (demo)'));

    await vi.waitFor(() => {
      expect(
        stub.callsTo('/api/v1/tasks').some((call) => call.headers['X-Dev-User'] === 'user-nhan-luc')
      ).toBe(true);
    });
  });

  it('báo không đủ quyền khi API trả 403', async () => {
    stubFetch((url) => {
      if (url.includes('/api/v1/conversations')) return jsonResponse({ items: [], next_cursor: null });
  if (url.endsWith('/api/health')) return jsonResponse(HEALTH_OK);
      if (url.includes('/api/v1/tasks')) {
        return errorResponse(403, 'forbidden', 'Không đủ quyền (task_read_denied).');
      }
      if (url.includes('/api/v1/notifications')) return jsonResponse({ items: [] });
      return undefined;
    });
    render(<App />);

    expect(await screen.findByText('Không đủ quyền với danh tính đang chọn.')).toBeVisible();
    expect(screen.getByText(/correlation_id/)).toBeVisible();
  });

  it('báo phụ thuộc chưa sẵn sàng khi API trả 503', async () => {
    stubFetch((url) => {
      if (url.includes('/api/v1/conversations')) return jsonResponse({ items: [], next_cursor: null });
  if (url.endsWith('/api/health')) return jsonResponse(HEALTH_OK);
      if (url.includes('/api/v1/tasks')) {
        return errorResponse(503, 'dependency_unavailable', 'Chưa cấu hình database cho API.');
      }
      if (url.includes('/api/v1/notifications')) return jsonResponse({ items: [] });
      return undefined;
    });
    render(<App />);

    expect(
      await screen.findByText(/Phụ thuộc chưa sẵn sàng \(thường là chưa cấu hình database/)
    ).toBeVisible();
  });
});

describe('Thông báo lấy từ API', () => {
  it('đánh dấu đã đọc gọi đúng endpoint kèm Idempotency-Key', async () => {
    const stub = stubFetch((url, init) => {
      if (url.includes('/api/v1/notifications/ntf-1/read') && init?.method === 'POST') {
        return jsonResponse({ ...NOTIFICATIONS.items[0], read_at: '2026-09-20T03:00:00Z' });
      }
      return defaultRoutes(url);
    });
    render(<App />);

    fireEvent.click(await screen.findByRole('button', { name: /Thông báo|Notifications/ }));
    fireEvent.click(await screen.findByText('Bạn được giao một việc mới'));

    fireEvent.click(await screen.findByRole('button', { name: /Thông báo|Notifications/ }));
    fireEvent.click(await screen.findByRole('button', { name: 'Đánh dấu đã đọc' }));

    await vi.waitFor(() => {
      expect(stub.callsTo('/api/v1/notifications/ntf-1/read')).toHaveLength(1);
    });
    const call = stub.callsTo('/api/v1/notifications/ntf-1/read')[0];
    expect(call.method).toBe('POST');
    expect(call.headers['Idempotency-Key']).toBeTruthy();
    expect(call.headers['X-Dev-User']).toBe('user-van-hanh');
  });
});

describe('Gate đăng nhập', () => {
  it('hiện màn đăng nhập khi chưa có phiên', () => {
    window.localStorage.clear();
    stubFetch(defaultRoutes);
    render(<App />);

    expect(screen.getByLabelText('Tên đăng nhập')).toBeVisible();
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('coi phiên có giá trị lạ như chưa đăng nhập', () => {
    window.localStorage.setItem(SESSION_STORAGE_KEY, 'khong-ton-tai');
    stubFetch(defaultRoutes);
    render(<App />);

    expect(screen.getByLabelText('Tên đăng nhập')).toBeVisible();
  });

  it('đăng nhập xong thì vào workspace và ghi phiên', async () => {
    window.localStorage.clear();
    stubFetch(defaultRoutes);
    render(<App />);

    fireEvent.change(screen.getByLabelText('Tên đăng nhập'), {
      target: { value: 'user-van-hanh' },
    });
    fireEvent.change(screen.getByLabelText('Mật khẩu'), { target: { value: 'abcdef' } });
    fireEvent.click(screen.getByRole('button', { name: 'Đăng nhập' }));

    expect(await screen.findByRole('button', { name: 'Đăng xuất' })).toBeVisible();
    expect(window.localStorage.getItem(SESSION_STORAGE_KEY)).toBe('user-van-hanh');
  });

  it('đăng xuất đưa về màn đăng nhập và xóa phiên', async () => {
    stubFetch(defaultRoutes);
    render(<App />);

    fireEvent.click(await screen.findByRole('button', { name: 'Đăng xuất' }));

    expect(screen.getByLabelText('Tên đăng nhập')).toBeVisible();
    expect(window.localStorage.getItem(SESSION_STORAGE_KEY)).toBeNull();
  });
});
