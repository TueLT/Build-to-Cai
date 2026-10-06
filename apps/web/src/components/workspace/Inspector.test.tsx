import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { Inspector } from './Inspector';
import { MANAGER, REVIEWER, WithDirectory, member, task } from '../../test/fixtures';
import { jsonResponse, stubFetch } from '../../test/apiStub';

const AGENT_DETAILS = { instructions: 'Điều phối việc rà soát.', model_ref: 'model-coordinator', tools: [], corpora: [],
  effects: ['assign_task'], delegate_ids: ['stock-analyst'] };

function renderInspector(memberId: string, withConfig: boolean, onConfigure = vi.fn()) {
  stubFetch((url) => {
    if (url.includes(`/api/v1/members/${memberId}`)) {
      return jsonResponse(member({ member_id: memberId, kind: 'agent', display_name: 'Điều phối mẫu', supervisor_ref: MANAGER,
        agent: withConfig ? AGENT_DETAILS : null }));
    }
    if (url.includes('/api/v1/routines')) return jsonResponse({ items: [], next_cursor: null });
    return undefined;
  });
  render(
    <WithDirectory>
      <Inspector devUser={MANAGER} selectedMemberId={memberId} selectedTask={null} taskDetail={null} taskDetailLoading={false}
        taskDetailError={null} onReloadTaskDetail={vi.fn()} onTaskChanged={vi.fn()} onClose={vi.fn()} onSelectMember={vi.fn()}
        onSelectTask={vi.fn()} onOpenConversation={vi.fn()} onStartAgentConversation={vi.fn()} onConfigureAgent={onConfigure}
        allTasks={[task({ task_id: 'task-of-agent', assignee_kind: 'agent', assignee_ref: memberId }),
          task({ task_id: 'task-of-reviewer', assignee_ref: REVIEWER })]} />
    </WithDirectory>
  );
}

describe('Inspector hồ sơ member', () => {
  it('profile thật từ /members/{id}; cấu hình agent khi API trả (agent.read)', async () => {
    const onConfigure = vi.fn();
    renderInspector('sample-orchestrator', true, onConfigure);
    expect(await screen.findByText('model-coordinator')).toBeInTheDocument();
    expect(screen.getByText('Điều phối việc rà soát.')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Cấu hình agent' }));
    expect(onConfigure).toHaveBeenCalledWith('sample-orchestrator');

    // Tab Công việc: task thật giao cho đúng member này.
    fireEvent.click(screen.getByRole('tab', { name: /Công việc \(1\)/ }));
    // Mã task không hiện thành chữ, chỉ nằm trong title của mục.
    expect(screen.getByTitle('task-of-agent')).toBeInTheDocument();
    expect(screen.queryByTitle('task-of-reviewer')).not.toBeInTheDocument();
  });

  it('không có agent.read: không hiện cấu hình, không có nút cấu hình', async () => {
    renderInspector('sample-orchestrator', false);
    expect(await screen.findByText('Cấu hình agent chỉ hiện với người có quyền agent.read.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Cấu hình agent' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Mở cuộc trò chuyện' })).toBeInTheDocument();
  });
});
