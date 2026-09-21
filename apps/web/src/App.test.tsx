import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import App from './App';
import { HEALTH_OK, errorResponse, jsonResponse, stubFetch } from './test/apiStub';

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

/** Route mặc định: health ok, tasks/notifications trả payload thật theo contract. */
function defaultRoutes(url: string): Response | undefined {
  if (url.includes('/api/v1/conversations')) return jsonResponse({ items: [], next_cursor: null });
  if (url.endsWith('/api/health')) return jsonResponse(HEALTH_OK);
  if (url.endsWith('/api/v1/stream')) return errorResponse(503, 'unavailable', 'Stream unavailable in this REST test');
  if (url.endsWith('/tasks/task-001/detail')) return jsonResponse({ task: TASKS.items[0], canonical_payload: null, source_refs: [], proposal_id: null, proposal_revision: null });
  if (url.endsWith('/tasks/task-001')) return jsonResponse(TASKS.items[0]);
  if (url.includes('/api/v1/tasks')) return jsonResponse(TASKS);
  if (url.includes('/api/v1/notifications')) return jsonResponse(NOTIFICATIONS);
  return undefined;
}

function openTasksPage() {
  fireEvent.click(screen.getByRole('button', { name: /Nhiệm vụ \/ Công việc/ }));
}

describe('Kết nối API', () => {
  it('hiển thị trạng thái chờ khi request chưa hoàn tất', () => {
    vi.stubGlobal('fetch', vi.fn(() => new Promise(() => {})));
    render(<App />);
    expect(screen.getByRole('status')).toHaveTextContent('Đang kiểm tra API');
  });

  it('hiển thị thành công khi API trả đúng health response', async () => {
    stubFetch(defaultRoutes);
    render(<App />);
    expect(await screen.findByText('API sẵn sàng')).toBeVisible();
  });

  it('cho phép thử lại sau lỗi HTTP', async () => {
    let healthCalls = 0;
    const stub = stubFetch((url) => {
      if (url.endsWith('/api/health')) {
        healthCalls += 1;
        return healthCalls === 1 ? new Response(null, { status: 503 }) : jsonResponse(HEALTH_OK);
      }
      return defaultRoutes(url);
    });
    render(<App />);
    fireEvent.click(await screen.findByRole('button', { name: 'Thử lại' }));
    expect(await screen.findByText('API sẵn sàng')).toBeVisible();
    expect(stub.callsTo('/api/health')).toHaveLength(2);
  });

  it('không coi response sai contract là kết nối thành công', async () => {
    stubFetch((url) => {
      if (url.endsWith('/api/health')) return jsonResponse({ status: 'ok' });
      return defaultRoutes(url);
    });
    render(<App />);
    expect(await screen.findByText('Không kết nối được API')).toBeVisible();
  });
});

describe('Danh sách task lấy từ API', () => {
  it('hiển thị task thật từ payload GET /api/v1/tasks', async () => {
    const stub = stubFetch(defaultRoutes);
    render(<App />);

    await waitFor(() => expect(screen.getByText('Chuyển việc cho nhân sự theo báo cáo tuần')).toBeVisible());

    openTasksPage();
    expect(await screen.findByText('Tổng hợp số liệu tài xế không hoạt động')).toBeVisible();
    expect(screen.getAllByText('task-001').length).toBeGreaterThan(0);
    // "Hoàn tất" xuất hiện cả ở option lọc lẫn dòng task; chỉ cần có trong bảng.
    expect(screen.getAllByText('Hoàn tất').length).toBeGreaterThan(1);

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

    await waitFor(() => expect(screen.getByText('Không đủ quyền với danh tính đang chọn.')).toBeVisible());
    await waitFor(() => expect(screen.getByText(/correlation_id/)).toBeVisible());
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

    await waitFor(() => expect(screen.getByText(/Phụ thuộc chưa sẵn sàng \(thường là chưa cấu hình database/)).toBeVisible());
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
