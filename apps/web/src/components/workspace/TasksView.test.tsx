import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { TasksView, filterTasks } from './TasksView';
import { HumanTaskActions } from './HumanTaskActions';
import { MANAGER, REVIEWER, WithDirectory, task } from '../../test/fixtures';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';
import { renderWithToaster } from '../../test/renderWithToaster';

/** Kết quả thao tác là thông báo đẩy (common/Toaster), nằm ngoài panel. */
const toasts = () => within(screen.getByRole('region', { name: 'Thông báo trạng thái' }));

const TASKS = [
  task({ task_id: 'task-assigned-to-me', assignee_ref: MANAGER, requester_ref: 'user-sample-director' }),
  task({ task_id: 'task-i-requested', assignee_ref: REVIEWER, requester_ref: MANAGER }),
  task({ task_id: 'task-agent', assignee_kind: 'agent', assignee_ref: 'sample-orchestrator', requester_ref: 'user-sample-director',
    status: 'in_progress' }),
];

function renderTasks(onSelectTask = vi.fn()) {
  render(
    <WithDirectory>
      <TasksView tasks={TASKS} devUser={MANAGER} loading={false} error={null} onReload={vi.fn()}
        onSelectTask={onSelectTask} onOpenNewTask={vi.fn()} />
    </WithDirectory>
  );
  return onSelectTask;
}

// Bảng không còn cột mã task; mã đầy đủ nằm ở title của nút mục tiêu (cột đầu).
const rowIds = () => screen.getAllByRole('row').slice(1)
  .map((row) => within(within(row).getAllByRole('cell')[0]).getByRole('button').getAttribute('title'));

describe('TasksView', () => {
  it('lọc giao cho tôi / tôi yêu cầu / tất cả được xem', () => {
    renderTasks();
    expect(rowIds()).toEqual(['task-assigned-to-me']);
    fireEvent.click(screen.getByRole('radio', { name: 'Tôi yêu cầu' }));
    expect(rowIds()).toEqual(['task-i-requested']);
    fireEvent.click(screen.getByRole('radio', { name: 'Tất cả được xem' }));
    expect(rowIds()).toEqual(['task-assigned-to-me', 'task-i-requested', 'task-agent']);
  });

  it('initialScope="all" (từ "Xem tất cả công việc"): mở sẵn tab Tất cả được xem', () => {
    render(
      <WithDirectory>
        <TasksView tasks={TASKS} devUser={MANAGER} loading={false} error={null} onReload={vi.fn()}
          onSelectTask={vi.fn()} onOpenNewTask={vi.fn()} initialScope="all" />
      </WithDirectory>
    );
    expect(screen.getByRole('radio', { name: 'Tất cả được xem' })).toBeChecked();
    expect(rowIds()).toEqual(['task-assigned-to-me', 'task-i-requested', 'task-agent']);
  });

  it('cột người nhận hiển thị người hay agent và tên từ danh bạ', () => {
    renderTasks();
    fireEvent.click(screen.getByRole('radio', { name: 'Tất cả được xem' }));
    const agentRow = screen.getAllByRole('row').find((row) => row.textContent?.includes('task-agent'))!;
    expect(within(agentRow).getByText('Agent')).toBeInTheDocument();
    expect(within(agentRow).getByText('Điều phối mẫu')).toBeInTheDocument();
    const userRow = screen.getAllByRole('row').find((row) => row.textContent?.includes('task-i-requested'))!;
    expect(within(userRow).getByText('Người')).toBeInTheDocument();
    expect(within(userRow).getByText('Chuyên viên rà soát 1')).toBeInTheDocument();
  });

  it('lọc theo loại người nhận và chọn task mở Inspector', () => {
    expect(filterTasks(TASKS, MANAGER, 'all', 'agent', 'all', '').map((item) => item.task_id)).toEqual(['task-agent']);
    expect(filterTasks(TASKS, MANAGER, 'all', 'user', 'all', 'requested').map((item) => item.task_id)).toEqual(['task-i-requested']);
    const onSelect = renderTasks();
    fireEvent.click(screen.getByRole('button', { name: 'Mục tiêu task-assigned-to-me' }));
    expect(onSelect).toHaveBeenCalledWith(TASKS[0]);
  });
});

describe('HumanTaskActions', () => {
  it('người nhận gửi kết quả: đúng body, có Idempotency-Key, báo đã gửi', async () => {
    const stub = stubFetch((url) => url.includes('/result')
      ? jsonResponse({ task_id: 't1', status: 'completed', outcome: 'cannot_do', version: 2, processing_status: 'accepted' }, 202)
      : undefined);
    const onChanged = vi.fn();
    renderWithToaster(<HumanTaskActions task={task({ task_id: 't1', assignee_ref: REVIEWER })} devUser={REVIEWER} onChanged={onChanged} />);
    expect(screen.queryByRole('form', { name: 'Hủy việc đã giao' })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Gửi kết quả' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Cần nhập tóm tắt kết quả.');
    expect(stub.calls).toHaveLength(0);

    fireEvent.click(screen.getByLabelText('Không làm được'));
    fireEvent.change(screen.getByLabelText('Tóm tắt kết quả'), { target: { value: 'Thiết bị không truy cập được' } });
    fireEvent.change(screen.getByLabelText('Tham chiếu (mỗi dòng một mục, tùy chọn)'), { target: { value: 'ảnh-1\n\n ảnh-2 ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Gửi kết quả' }));

    expect(await toasts().findByText(/Đã gửi kết quả/)).toBeInTheDocument();
    const [call] = stub.callsTo('/api/v1/tasks/t1/result');
    expect(call.method).toBe('POST');
    expect(call.body).toEqual({ outcome: 'cannot_do', summary: 'Thiết bị không truy cập được', refs: ['ảnh-1', 'ảnh-2'] });
    expect(call.headers['X-Dev-User']).toBe(REVIEWER);
    expect(call.headers['Idempotency-Key']).toBeTruthy();
    expect(onChanged).toHaveBeenCalled();
  });

  it('người yêu cầu hủy việc; lỗi API hiển thị rõ', async () => {
    let attempt = 0;
    const stub = stubFetch((url) => {
      if (!url.includes('/cancel')) return undefined;
      attempt += 1;
      return attempt === 1 ? errorResponse(409, 'conflict', 'Task đã có kết quả')
        : jsonResponse({ task_id: 't2', status: 'cancelled', outcome: 'cannot_do', version: 3, processing_status: 'accepted' }, 202);
    });
    renderWithToaster(<HumanTaskActions task={task({ task_id: 't2' })} devUser={MANAGER} onChanged={vi.fn()} />);
    expect(screen.queryByRole('button', { name: 'Gửi kết quả' })).not.toBeInTheDocument();

    // Hủy là thao tác không hoàn tác: form chỉ mở sau khi bấm "Hủy việc" ở thanh đáy, "Không hủy" thì đóng lại.
    // Nút mở và nút xác nhận cùng nhãn nhưng không cùng hiện (mở form thì nút mở được thay bằng form).
    expect(screen.queryByLabelText('Lý do hủy (tùy chọn)')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Hủy việc' }));
    fireEvent.click(screen.getByRole('button', { name: 'Không hủy' }));
    expect(screen.queryByLabelText('Lý do hủy (tùy chọn)')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Hủy việc' }));
    fireEvent.change(screen.getByLabelText('Lý do hủy (tùy chọn)'), { target: { value: 'Không còn cần' } });
    fireEvent.click(screen.getByRole('button', { name: 'Hủy việc' }));
    expect(await toasts().findByRole('alert')).toHaveTextContent('Task đã có kết quả');
    fireEvent.click(screen.getByRole('button', { name: 'Hủy việc' }));
    expect(await toasts().findByText(/Đã hủy việc/)).toBeInTheDocument();
    expect(stub.callsTo('/cancel').map((call) => call.body)).toEqual([{ reason: 'Không còn cần' }, { reason: 'Không còn cần' }]);
  });

  it('task đã có kết quả chỉ hiển thị kết quả, không còn thao tác', () => {
    render(<HumanTaskActions devUser={REVIEWER} onChanged={vi.fn()} task={task({
      task_id: 't3', status: 'completed',
      human_result: { outcome: 'done', reason: 'submitted', summary: 'Đã kiểm tra xong', refs: [] },
    })} />);
    expect(screen.getByText('Đã kiểm tra xong')).toBeInTheDocument();
    expect(screen.getByText('Người nhận gửi')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Gửi kết quả' })).not.toBeInTheDocument();
  });
});
