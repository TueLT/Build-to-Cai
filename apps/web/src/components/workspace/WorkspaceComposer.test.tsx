import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { WorkspaceView } from './WorkspaceView';
import { AGENTS, MANAGER, WithDirectory, directoryValue } from '../../test/fixtures';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';

/**
 * Ô "Giao việc" ở Trang chính: chưa biết agent nhận việc (danh bạ chưa về, hoặc org chưa có agent) thì giữ nút gửi và nói
 * lý do, không để người dùng gửi rồi nhận lỗi `no_target_agent`.
 */
function renderComposer(targetAgentId: string, directory = directoryValue()) {
  stubFetch((url) => {
    if (url.includes('/configuration')) return errorResponse(403, 'forbidden', 'Không được phép');
    if (url.includes('/api/v1/routines')) return jsonResponse({ items: [], next_cursor: null });
    return undefined;
  });
  const onAssignWork = vi.fn();
  render(
    <WithDirectory value={directory}>
      <WorkspaceView devUser={MANAGER} tasks={[]} userName="Manager" tasksLoading={false} tasksError={null}
        onReloadTasks={vi.fn()} notifications={[]} notificationsLoading={false} notificationsError={null}
        onReloadNotifications={vi.fn()} onOpenNotificationTarget={vi.fn()} onMarkNotificationRead={vi.fn()}
        conversations={[]} onOpenConversation={vi.fn()} onSelectTask={vi.fn()} onViewAllTasks={vi.fn()}
        targetAgentId={targetAgentId} onChangeTargetAgent={vi.fn()} onAssignWork={onAssignWork} sending={false}
        selectedAgentId={null} onSelectAgent={vi.fn()} />
    </WithDirectory>,
  );
  fireEvent.change(screen.getByPlaceholderText('Mô tả công việc cần giao'), { target: { value: 'Rà soát kho A' } });
  return { onAssignWork, send: screen.getByRole('button', { name: 'Giao việc' }) };
}

describe('Ô giao việc ở Trang chính', () => {
  it('danh bạ agent chưa về: nút gửi bị giữ, báo đang tải', () => {
    const { send, onAssignWork } = renderComposer('', directoryValue({ agents: [], agentsLoading: true }));
    expect(screen.getByText('Đang tải danh sách agent…')).toHaveAttribute('role', 'status');
    expect(send).toBeDisabled();
    fireEvent.submit(send.closest('form')!);
    expect(onAssignWork).not.toHaveBeenCalled();
  });

  it('org chưa có agent: nói rõ không có agent để giao việc', () => {
    const { send } = renderComposer('', directoryValue({ agents: [] }));
    expect(screen.getByText('Tổ chức chưa có agent nào để giao việc.')).toHaveAttribute('role', 'status');
    expect(send).toBeDisabled();
  });

  it('đã có agent nhận việc: gửi được', () => {
    const { send, onAssignWork } = renderComposer(AGENTS[0].agent_id);
    expect(screen.queryByText('Đang tải danh sách agent…')).toBeNull();
    fireEvent.click(send);
    expect(onAssignWork).toHaveBeenCalledWith('Rà soát kho A');
  });
});
