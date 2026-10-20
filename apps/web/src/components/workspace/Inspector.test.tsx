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
        allTasks={[task({ task_id: 'task-of-agent', assignee_kind: 'agent', assignee_ref: memberId,
          objective: '**Rà soát** kho `A`:\n- tồn kho' }),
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
    fireEvent.click(screen.getByRole('button', { name: 'Xem cấu hình agent' }));
    expect(onConfigure).toHaveBeenCalledWith('sample-orchestrator');

    // Tab Công việc: task thật giao cho đúng member này.
    fireEvent.click(screen.getByRole('tab', { name: /Công việc \(1\)/ }));
    // Mã task không hiện thành chữ, chỉ nằm trong title của mục.
    expect(screen.getByTitle('task-of-agent')).toHaveTextContent('Rà soát kho A: tồn kho');
    expect(screen.queryByTitle('task-of-reviewer')).not.toBeInTheDocument();
  });

  it('Spec 097: tiêu đề chi tiết việc là chữ đầy đủ không còn markdown', () => {
    stubFetch(() => undefined);
    render(
      <WithDirectory>
        <Inspector devUser={MANAGER} selectedMemberId={null} taskDetail={null} taskDetailLoading={false}
          selectedTask={task({ task_id: 'task-md', objective: '**Kiểm tra** máy in `tầng 3`:\n- cáp mạng\n- [IP tĩnh](cai:ticket/3)' })}
          taskDetailError={null} onReloadTaskDetail={vi.fn()} onTaskChanged={vi.fn()} onClose={vi.fn()} onSelectMember={vi.fn()}
          onSelectTask={vi.fn()} onOpenConversation={vi.fn()} onStartAgentConversation={vi.fn()} onConfigureAgent={vi.fn()}
          allTasks={[]} />
      </WithDirectory>
    );
    expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent(/^Kiểm tra máy in tầng 3: cáp mạng IP tĩnh$/);
  });

  it('không có agent.read: không hiện cấu hình, không có nút cấu hình', async () => {
    renderInspector('sample-orchestrator', false);
    expect(await screen.findByText('Bạn chưa có quyền xem cấu hình agent này.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Xem cấu hình agent' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Mở cuộc trò chuyện' })).toBeInTheDocument();
  });
});

describe('Inspector — sửa người trong hồ sơ (Spec 061)', () => {
  function withAdmin(canManage: boolean) {
    stubFetch((url) => {
      if (url.includes('/api/v1/admin/roles')) {
        return canManage ? jsonResponse({ org_id: 'org-sample', template_version: 3, can_manage: true, roles: [] })
          : jsonResponse({ org_id: 'org-sample', template_version: 3, can_manage: false, roles: [] });
      }
      if (url.includes(`/api/v1/members/${REVIEWER}`)) return jsonResponse(member({ member_id: REVIEWER, display_name: 'Chuyên viên rà soát 1', role_ids: ['reviewer'], reports_to: MANAGER }));
      if (url.includes('/api/v1/routines')) return jsonResponse({ items: [], next_cursor: null });
      return undefined;
    });
    render(
      <WithDirectory>
        <Inspector devUser={MANAGER} selectedMemberId={REVIEWER} selectedTask={null} taskDetail={null} taskDetailLoading={false}
          taskDetailError={null} onReloadTaskDetail={vi.fn()} onTaskChanged={vi.fn()} onClose={vi.fn()} onSelectMember={vi.fn()}
          onSelectTask={vi.fn()} onOpenConversation={vi.fn()} onStartAgentConversation={vi.fn()} onConfigureAgent={vi.fn()} allTasks={[]} />
      </WithDirectory>
    );
  }

  it('người có role.manage thấy nút Sửa và mở được hộp thoại sửa; người khác không thấy', async () => {
    withAdmin(true);
    fireEvent.click(await screen.findByRole('button', { name: 'Sửa' }));
    expect(screen.getByRole('dialog', { name: 'Sửa Chuyên viên rà soát 1' })).toBeInTheDocument();
  });

  it('không có role.manage: không có nút Sửa', async () => {
    withAdmin(false);
    await screen.findByText('Chuyên viên rà soát 1');
    expect(screen.queryByRole('button', { name: 'Sửa' })).not.toBeInTheDocument();
  });
});
