import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ActivityView, ActivityWorkItem, RoutineView } from '../../api/client';
import { renderWithToaster } from '../../test/renderWithToaster';
import { ActivityPanel } from './ActivityPanel';
import { COMPLETED_STEP, workTime, workTitle } from './activityModel';

const getActivity = vi.fn();
const cancelRequest = vi.fn();
const cancelWaitingRequest = vi.fn();
const stopRun = vi.fn();
const updateRoutine = vi.fn();
vi.mock('../../api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/client')>()),
  getActivity: (...args: unknown[]) => getActivity(...args),
  cancelRequest: (...args: unknown[]) => cancelRequest(...args),
  cancelWaitingRequest: (...args: unknown[]) => cancelWaitingRequest(...args),
  stopRun: (...args: unknown[]) => stopRun(...args),
  updateRoutine: (...args: unknown[]) => updateRoutine(...args),
}));

function work(overrides: Partial<ActivityWorkItem>): ActivityWorkItem {
  return {
    request_id: 'req_1', version: 3, conversation_id: 'conv_1', conversation_title: 'Đơn xuất trễ kho-a', agent_id: 'agent-orch',
    task_number: 1, text: 'Tổng hợp đơn xuất trễ kho-a', state: 'queued', run_id: null, created_at: '2026-10-22T01:00:00Z',
    started_at: null, finished_at: null, stop: 'cancel', routine_id: null, ...overrides,
  };
}

const routine = {
  routine_id: 'rtn_1', agent_id: 'agent-orch', task_content: 'Báo cáo tồn kho sáng', schedule: '08:00', timezone: 'Asia/Ho_Chi_Minh',
  weekdays: null, frequency: 'daily', enabled: true, version: 2, creator_ref: 'user-a', conversation_id: 'conv_r',
  next_scheduled_at: '2026-10-23T01:00:00Z', state: 'active',
} as RoutineView;

function view(overrides: Partial<ActivityView> = {}): ActivityView {
  return {
    in_progress: [
      work({}),
      work({ request_id: 'req_2', state: 'waiting_you', stop: 'cancel_waiting', run_id: 'run_2', started_at: '2026-10-22T01:01:00Z' }),
      work({ request_id: 'req_3', state: 'working', stop: 'stop_run', run_id: 'run_3', conversation_title: null, task_number: 2,
        text: 'So với tuần trước', routine_id: 'rtn_1' }),
    ],
    scheduled: [routine],
    completed: [work({ request_id: 'req_0', state: 'finished', stop: null, finished_at: '2026-10-22T00:30:00Z' })],
    next_cursor: null,
    ...overrides,
  };
}

const rowOf = (id: string) => screen.getAllByTestId('activity-item').find(row => row.textContent?.includes(id))!;

beforeEach(() => {
  for (const mock of [getActivity, cancelRequest, cancelWaitingRequest, stopRun, updateRoutine]) mock.mockReset();
});

/** Spec 166 (AC-1): ba phần của màn Hoạt động; Dừng gọi đúng route theo `stop`; tạm dừng lịch là nút riêng. */
describe('ActivityPanel', () => {
  it('hiện Đang làm, Đã lên lịch, Đã xong với trạng thái bằng lời', async () => {
    getActivity.mockResolvedValue(view());
    renderWithToaster(<ActivityPanel devUser="user-a" onOpenConversation={vi.fn()} />);
    expect(await screen.findByRole('heading', { name: /Đang làm \(3\)/ })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: /Đã lên lịch \(1\)/ })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: /Đã xong \(1\)/ })).toBeInTheDocument();
    expect(screen.getByText('Chờ bạn')).toBeInTheDocument();
    expect(screen.getByText('Đang chờ lượt')).toBeInTheDocument();
    expect(screen.getByText('Xong')).toBeInTheDocument();
    // Không có tên hội thoại: tiêu đề là đoạn đầu của việc; việc mở từ lịch chạy ghi rõ.
    expect(screen.getByText('So với tuần trước')).toBeInTheDocument();
    expect(screen.getByText(/từ lịch chạy/)).toBeInTheDocument();
    expect(getActivity).toHaveBeenCalledWith({ agentId: undefined, limit: COMPLETED_STEP }, expect.objectContaining({ devUser: 'user-a' }));
  });

  it('Dừng hỏi lại rồi gọi route theo trạng thái: hủy request, hủy việc đang chờ, dừng run gốc', async () => {
    getActivity.mockResolvedValue(view());
    cancelRequest.mockResolvedValue({});
    cancelWaitingRequest.mockResolvedValue({});
    stopRun.mockResolvedValue({});
    renderWithToaster(<ActivityPanel devUser="user-a" onOpenConversation={vi.fn()} />);
    await screen.findByRole('heading', { name: /Đang làm/ });

    fireEvent.click(within(rowOf('Tổng hợp đơn xuất trễ')).getAllByRole('button', { name: /^Dừng/ })[0]);
    expect(screen.getAllByText(/Phần đã làm vẫn ở hội thoại/)).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: 'Dừng việc' }));
    await waitFor(() => expect(cancelRequest).toHaveBeenCalledWith('req_1', 3, { devUser: 'user-a' }));
    expect(await screen.findByText('Đã dừng việc.')).toBeInTheDocument();

    const waiting = screen.getAllByTestId('activity-item')[1];
    fireEvent.click(within(waiting).getByRole('button', { name: /^Dừng/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Dừng việc' }));
    await waitFor(() => expect(cancelWaitingRequest).toHaveBeenCalledWith('req_2', 3, { devUser: 'user-a' }));

    fireEvent.click(within(rowOf('So với tuần trước')).getByRole('button', { name: /^Dừng/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Dừng việc' }));
    await waitFor(() => expect(stopRun).toHaveBeenCalledWith('run_3', { devUser: 'user-a' }));
  });

  it('Không trong lời hỏi lại thì không dừng; việc đã xong không có nút Dừng', async () => {
    getActivity.mockResolvedValue(view());
    renderWithToaster(<ActivityPanel devUser="user-a" onOpenConversation={vi.fn()} />);
    await screen.findByRole('heading', { name: /Đang làm/ });
    fireEvent.click(within(screen.getAllByTestId('activity-item')[0]).getByRole('button', { name: /^Dừng/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Không' }));
    expect(cancelRequest).not.toHaveBeenCalled();
    const done = screen.getAllByTestId('activity-item')[3];
    expect(within(done).queryByRole('button', { name: /^Dừng/ })).toBeNull();
  });

  it('Mở đi tới hội thoại; Tạm dừng lịch tắt routine với version hiện tại', async () => {
    getActivity.mockResolvedValue(view());
    updateRoutine.mockResolvedValue({ ...routine, enabled: false });
    const onOpen = vi.fn();
    renderWithToaster(<ActivityPanel devUser="user-a" onOpenConversation={onOpen} />);
    await screen.findByRole('heading', { name: /Đang làm/ });
    fireEvent.click(screen.getByRole('button', { name: 'Mở hội thoại của "So với tuần trước"' }));
    expect(onOpen).toHaveBeenCalledWith('conv_1');
    fireEvent.click(screen.getByRole('button', { name: 'Tạm dừng lịch "Báo cáo tồn kho sáng"' }));
    await waitFor(() => expect(updateRoutine).toHaveBeenCalledWith('rtn_1', { expected_version: 2, enabled: false }, { devUser: 'user-a' }));
    expect(await screen.findByText(/Đã tạm dừng lịch/)).toBeInTheDocument();
  });

  it('một agent: không lặp tên agent; Xem thêm tải thêm 20 dòng Đã xong', async () => {
    getActivity.mockResolvedValue(view({ next_cursor: 'c1' }));
    renderWithToaster(<ActivityPanel devUser="user-a" agentId="agent-orch" onOpenConversation={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Xem thêm' }));
    await waitFor(() => expect(getActivity).toHaveBeenLastCalledWith({ agentId: 'agent-orch', limit: COMPLETED_STEP * 2 },
      expect.objectContaining({ devUser: 'user-a' })));
    expect(screen.queryByText(/agent-orch ·/)).toBeNull();
  });

  it('trống thì nói rõ từng phần', async () => {
    getActivity.mockResolvedValue(view({ in_progress: [], scheduled: [], completed: [] }));
    renderWithToaster(<ActivityPanel devUser="user-a" onOpenConversation={vi.fn()} />);
    expect(await screen.findByText('Không có việc nào đang làm.')).toBeInTheDocument();
    expect(screen.getByText('Không có lịch chạy nào đang bật.')).toBeInTheDocument();
    expect(screen.getByText('Chưa có việc nào xong trong 7 ngày qua.')).toBeInTheDocument();
  });
});

describe('activityModel', () => {
  it('thời điểm của dòng: gửi, bắt đầu, xong', () => {
    expect(workTime(work({}))).toEqual({ key: 'queuedAt', value: '2026-10-22T01:00:00Z' });
    expect(workTime(work({ state: 'working', started_at: '2026-10-22T01:02:00Z' })).key).toBe('startedAt');
    expect(workTime(work({ state: 'finished', finished_at: '2026-10-22T01:05:00Z' })).key).toBe('finishedAt');
  });

  it('tiêu đề: tên hội thoại, không thì đoạn đầu của việc', () => {
    expect(workTitle(work({}))).toBe('Đơn xuất trễ kho-a');
    expect(workTitle(work({ conversation_title: '  ' }))).toBe('Tổng hợp đơn xuất trễ kho-a');
  });
});
