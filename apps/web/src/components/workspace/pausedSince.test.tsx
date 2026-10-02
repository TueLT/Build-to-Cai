import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { ConversationView } from '../../api/client';
import { WorkspaceView } from './WorkspaceView';
import { formatPausedSince } from './pausedSince';
import { AGENTS, MANAGER, WithDirectory, task } from '../../test/fixtures';
import { errorResponse, stubFetch } from '../../test/apiStub';

/** Spec 045 (quyết định 02/10/2026): request tạm dừng không hết hạn, luôn hiện rõ "Đã tạm dừng từ …". */

describe('formatPausedSince', () => {
  const now = new Date(2026, 9, 2, 15, 0);

  it('cùng ngày chỉ giờ:phút; khác ngày thêm ngày/tháng; khác năm thêm năm', () => {
    expect(formatPausedSince(new Date(2026, 9, 2, 9, 5).toISOString(), 'vi', now)).toBe('09:05');
    const otherDay = formatPausedSince(new Date(2026, 8, 30, 9, 5).toISOString(), 'vi', now);
    expect(otherDay).toContain('09:05');
    expect(otherDay).toContain('30/09');
    expect(otherDay).not.toContain('2026');
    expect(formatPausedSince(new Date(2025, 11, 31, 9, 5).toISOString(), 'en', now)).toContain('2025');
    expect(formatPausedSince('không phải ngày', 'vi', now)).toBe('không phải ngày');
  });
});

describe('Workspace: request đang tạm dừng', () => {
  const PAUSED_AT = '2026-10-01T02:30:00Z';
  const conversations: ConversationView[] = [
    { conversation_id: 'conv-paused', target_agent_id: AGENTS[0].agent_id, created_at: '2026-10-01T01:00:00Z', version: 1,
      title: 'Rà soát tồn kho tuần này', thread_count: 0, paused_at: PAUSED_AT },
    { conversation_id: 'conv-other', target_agent_id: AGENTS[0].agent_id, created_at: '2026-10-01T00:00:00Z', version: 1,
      title: 'Hỏi chính sách', thread_count: 0, paused_at: null },
  ];
  const label = `Đã tạm dừng từ ${formatPausedSince(PAUSED_AT, 'vi')}`;

  function renderWorkspace(onOpenConversation = vi.fn()) {
    // Sơ đồ agent đọc cấu hình/hoạt động; không liên quan tới test này nên trả 403.
    stubFetch(() => errorResponse(403, 'forbidden', 'Không có quyền'));
    render(
      <WithDirectory>
        <WorkspaceView devUser={MANAGER} userName="Manager"
          tasks={[task({ task_id: 'task-paused', status: 'waiting', conversation_id: 'conv-paused', objective: 'Rà soát kho' })]}
          tasksLoading={false} tasksError={null} onReloadTasks={vi.fn()} notifications={[]}
          notificationsLoading={false} notificationsError={null} onReloadNotifications={vi.fn()}
          onOpenNotificationTarget={vi.fn()} onMarkNotificationRead={vi.fn()} conversations={conversations}
          onOpenConversation={onOpenConversation} onSelectTask={vi.fn()} onViewAllTasks={vi.fn()}
          targetAgentId={AGENTS[0].agent_id} onChangeTargetAgent={vi.fn()} onAssignWork={vi.fn()} sending={false}
          selectedAgentId={null} onSelectAgent={vi.fn()} />
      </WithDirectory>
    );
  }

  it('"Cần xử lý" có mục hội thoại tạm dừng với thời gian, mở được hội thoại; task cùng hội thoại không lặp lại', () => {
    const onOpenConversation = vi.fn();
    renderWorkspace(onOpenConversation);
    expect(screen.getByRole('tab', { name: 'Cần xử lý (1)' })).toHaveAttribute('aria-selected', 'true');
    const panel = screen.getByRole('tabpanel', { name: 'Cần xử lý' });
    const items = within(panel).getAllByRole('listitem');
    expect(items).toHaveLength(1);
    expect(items[0]).toHaveTextContent('Rà soát tồn kho tuần này');
    expect(items[0]).toHaveTextContent(label);
    fireEvent.click(within(items[0]).getByRole('button', { name: 'Mở chat' }));
    expect(onOpenConversation).toHaveBeenCalledWith('conv-paused');
  });

  it('"Tất cả công việc": task của hội thoại tạm dừng ghi "Đã tạm dừng từ …"', () => {
    renderWorkspace();
    fireEvent.click(screen.getByRole('tab', { name: 'Tất cả công việc' }));
    const panel = screen.getByRole('tabpanel', { name: 'Tất cả công việc' });
    expect(within(panel).getByRole('listitem')).toHaveTextContent(label);
  });
});
