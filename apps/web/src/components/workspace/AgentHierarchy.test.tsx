import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { WorkspaceStreamContext, type ActivitySignal, type WorkspaceStream } from '../../api/useWorkspaceStream';
import { WorkspaceView } from './WorkspaceView';
import { RegistryAgentProfile } from './RegistryAgentProfile';
import { AGENTS, MANAGER, MEMBERS, WithDirectory, directoryValue, member, task } from '../../test/fixtures';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';

const COORDINATOR = AGENTS[0].agent_id;
const SPECIALIST = AGENTS[1].agent_id;

function config(agentId: string, overrides: Record<string, unknown> = {}) {
  const agent = AGENTS.find((item) => item.agent_id === agentId)!;
  return {
    agent_id: agentId, name: agent.name, description: agent.description, role: agent.description,
    applied_revision: 2, pending_revision: null, version: 2,
    instructions: 'Hướng dẫn mẫu.', model_ref: 'model-sample', model_catalog: ['model-sample'], model_labels: {},
    delegate_agent_ids: [], tool_ids: [], tool_catalog: [], skill_ids: [], skill_catalog: [], ...overrides,
  };
}

/** Viewer có agent.read: cấu hình coordinator đọc được, coordinator giao cho specialist. */
function stubReadable() {
  return stubFetch((url) => {
    if (url.includes(`/api/v1/agents/${COORDINATOR}/configuration`)) {
      return jsonResponse(config(COORDINATOR, { delegate_agent_ids: [SPECIALIST] }));
    }
    if (url.includes(`/api/v1/agents/${SPECIALIST}/configuration`)) {
      return jsonResponse(config(SPECIALIST, { tool_ids: ['metrics_query'], skill_ids: ['stock-review'] }));
    }
    if (url.includes('/api/v1/routines')) return jsonResponse({ items: [], next_cursor: null });
    return undefined;
  });
}

const details = (delegates: string[]) => ({ instructions: '', model_ref: 'model-sample', tools: [], corpora: [],
  effects: [], delegate_ids: delegates });

/** Danh bạ của viewer có agent.read trên mọi agent: `/members` trả `agent` (cùng kiểm quyền với route cấu hình). */
function readableDirectory(delegates: Record<string, string[]> = { [COORDINATOR]: [SPECIALIST] }) {
  const withDetails = [
    ...MEMBERS.map((item) => item.member_id === COORDINATOR ? member({ ...item, agent: details(delegates[COORDINATOR] ?? []) }) : item),
    member({ member_id: SPECIALIST, kind: 'agent', display_name: 'Phân tích mẫu', agent: details(delegates[SPECIALIST] ?? []) }),
  ];
  return directoryValue({ members: new Map(withDetails.map((item) => [item.member_id, item])) });
}

/** Viewer thiếu agent.read: mọi cấu hình trả 403. */
function stubDenied() {
  return stubFetch((url) => {
    if (url.includes('/configuration')) return errorResponse(403, 'forbidden', 'Không được phép');
    if (url.includes('/api/v1/routines')) return jsonResponse({ items: [], next_cursor: null });
    return undefined;
  });
}

function renderWorkspace(onSelectAgent = vi.fn(), directory = directoryValue()) {
  render(
    <WithDirectory value={directory}>
      <WorkspaceView devUser={MANAGER} tasks={[task({ task_id: 'task-1', assignee_kind: 'agent', assignee_ref: SPECIALIST, status: 'in_progress' })]}
        userName="Manager" tasksLoading={false} tasksError={null} onReloadTasks={vi.fn()} notifications={[]}
        notificationsLoading={false} notificationsError={null} onReloadNotifications={vi.fn()}
        onOpenNotificationTarget={vi.fn()} onMarkNotificationRead={vi.fn()} conversations={[]}
        onOpenConversation={vi.fn()} onSelectTask={vi.fn()} onViewAllTasks={vi.fn()}
        targetAgentId={COORDINATOR} onChangeTargetAgent={vi.fn()} onAssignWork={vi.fn()} sending={false}
        selectedAgentId={null} onSelectAgent={onSelectAgent} />
    </WithDirectory>
  );
}

describe('Sơ đồ phân cấp agent trên Workspace', () => {
  it('vẽ agent từ danh bạ, trạng thái theo task thật; chọn agent mở hồ sơ', async () => {
    const stub = stubReadable();
    const onSelectAgent = vi.fn();
    renderWorkspace(onSelectAgent, readableDirectory({}));

    const section = screen.getByRole('region', { name: 'Sơ đồ phân cấp agent' });
    const specialist = await within(section).findByRole('button', { name: /Phân tích mẫu — Phân tích — Đang xử lý/ });
    expect(within(section).getByRole('button', { name: /Điều phối mẫu — Điều phối — Không có việc/ })).toBeInTheDocument();
    // Graph hợp nhất (Spec 015): agent nào cũng có thể giao việc, nên đọc cấu hình của mọi agent.
    await waitFor(() => expect(stub.callsTo(`/agents/${COORDINATOR}/configuration`)).toHaveLength(1));
    await waitFor(() => expect(stub.callsTo(`/agents/${SPECIALIST}/configuration`)).toHaveLength(1));
    expect(screen.queryByText(/quan hệ giao việc giữa các agent được ẩn/)).not.toBeInTheDocument();

    fireEvent.keyDown(specialist, { key: 'Enter' });
    expect(onSelectAgent).toHaveBeenCalledWith(SPECIALIST);
  });

  it('trạng thái theo run đang hoạt động của viewer (cả agent con không có task); có tín hiệu hoạt động thì đọc lại', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let activity = [{ agent_id: COORDINATOR, state: 'working', working_runs: 1, waiting_runs: 0 }];
    const stub = stubFetch((url) => {
      if (url.endsWith('/api/v1/agent-activity')) return jsonResponse({ items: activity });
      if (url.includes('/configuration')) return errorResponse(403, 'forbidden', 'Không được phép');
      if (url.includes('/api/v1/routines')) return jsonResponse({ items: [], next_cursor: null });
      return undefined;
    });
    const listeners = new Set<(signal: ActivitySignal) => void>();
    const stream: WorkspaceStream = {
      revision: 0, status: 'live', retry: vi.fn(), subscribeAnswerDeltas: () => () => {},
      subscribeReasoningDeltas: () => () => {},
      subscribeActivity: (listener) => { listeners.add(listener); return () => { listeners.delete(listener); }; },
      subscribeTyping: () => () => {}, subscribePlanDrafting: () => () => {}, subscribeNotifications: () => () => {},
    };
    render(
      <WorkspaceStreamContext.Provider value={stream}>
        <WithDirectory>
          <WorkspaceView devUser={MANAGER} tasks={[task({ task_id: 'task-root', assignee_kind: 'agent', assignee_ref: COORDINATOR, status: 'waiting' })]}
            userName="Manager" tasksLoading={false} tasksError={null} onReloadTasks={vi.fn()} notifications={[]}
            notificationsLoading={false} notificationsError={null} onReloadNotifications={vi.fn()}
            onOpenNotificationTarget={vi.fn()} onMarkNotificationRead={vi.fn()} conversations={[]}
            onOpenConversation={vi.fn()} onSelectTask={vi.fn()} onViewAllTasks={vi.fn()}
            targetAgentId={COORDINATOR} onChangeTargetAgent={vi.fn()} onAssignWork={vi.fn()} sending={false}
            selectedAgentId={null} onSelectAgent={vi.fn()} />
        </WithDirectory>
      </WorkspaceStreamContext.Provider>
    );
    const section = screen.getByRole('region', { name: 'Sơ đồ phân cấp agent' });
    // Agent gốc đang điều phối: task của nó là "waiting" nhưng run đang hoạt động thắng → đang xử lý.
    expect(await within(section).findByRole('button', { name: /Điều phối mẫu — Điều phối — Đang xử lý/ })).toBeInTheDocument();
    expect(within(section).getByRole('button', { name: /Phân tích mẫu — Phân tích — Không có việc/ })).toBeInTheDocument();

    // Run con bắt đầu chỉ phát tín hiệu hoạt động (không tăng revision): gom lại rồi đọc lại.
    activity = [...activity, { agent_id: SPECIALIST, state: 'waiting', working_runs: 0, waiting_runs: 1 }];
    act(() => { for (const listener of listeners) { listener({ kind: 'changed', rootRunId: 'run-1' }); listener({ kind: 'changed', rootRunId: 'run-1' }); } });
    await act(async () => { await vi.advanceTimersByTimeAsync(1600); });
    expect(await within(section).findByRole('button', { name: /Phân tích mẫu — Phân tích — Đang chờ xử lý/ })).toBeInTheDocument();
    expect(stub.callsTo('/agent-activity')).toHaveLength(2);
    vi.useRealTimers();
  });

  it('403 khi đọc cấu hình: vẫn vẽ agent, báo quan hệ bị ẩn, không hiện lỗi', async () => {
    stubDenied();
    renderWorkspace();
    const section = screen.getByRole('region', { name: 'Sơ đồ phân cấp agent' });
    expect(await within(section).findByText('Bạn chưa có quyền xem cấu hình agent nên quan hệ giao việc giữa các agent được ẩn.')).toBeInTheDocument();
    expect(within(section).getByRole('button', { name: /Phân tích mẫu/ })).toBeInTheDocument();
    expect(within(section).queryByRole('alert')).not.toBeInTheDocument();
  });

  it('viewer không có agent.read (danh bạ không trả `agent`): không gọi thử cấu hình từng agent, báo quan hệ bị ẩn', async () => {
    const stub = stubDenied();
    renderWorkspace();
    const section = screen.getByRole('region', { name: 'Sơ đồ phân cấp agent' });
    await within(section).findByRole('button', { name: /Phân tích mẫu/ });
    expect(await within(section).findByText(/quan hệ giao việc giữa các agent được ẩn/)).toBeInTheDocument();
    expect(stub.callsTo('/configuration')).toHaveLength(0);
  });

  it('403 cấu hình nhưng hồ sơ member có agent.read: dùng delegate_ids của member, không báo ẩn', async () => {
    stubDenied();
    // Graph hợp nhất: quan hệ chỉ đầy đủ khi biết delegate của mọi agent (kể cả agent không giao việc).
    renderWorkspace(vi.fn(), readableDirectory());
    const section = screen.getByRole('region', { name: 'Sơ đồ phân cấp agent' });
    await within(section).findByRole('button', { name: /Phân tích mẫu/ });
    await waitFor(() => expect(within(section).queryByText(/quan hệ giao việc giữa các agent được ẩn/)).not.toBeInTheDocument());
  });
});

function renderProfile(agentId: string, onConfigure = vi.fn(), directory = directoryValue()) {
  render(
    <WithDirectory value={directory}>
      <RegistryAgentProfile agentId={agentId} devUser={MANAGER} tasks={[]} onClose={vi.fn()} onSelectAgent={vi.fn()}
        onSelectTask={vi.fn()} onStartConversation={vi.fn()} onConfigureAgent={onConfigure} onOpenConversation={vi.fn()} />
    </WithDirectory>
  );
}

describe('RegistryAgentProfile', () => {
  it('cấu hình đọc được: model, tool, skill, coordinator giao việc; nút cấu hình gửi agent_id', async () => {
    stubReadable();
    const onConfigure = vi.fn();
    renderProfile(SPECIALIST, onConfigure, readableDirectory({}));
    expect(await screen.findByText('metrics_query')).toBeInTheDocument();
    expect(screen.getByText('stock-review')).toBeInTheDocument();
    expect(screen.getByText('Revision v2')).toBeInTheDocument();
    // "Nhận việc từ" lấy từ delegate_agent_ids của coordinator.
    expect(await screen.findByRole('button', { name: /Điều phối mẫu/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Xem cấu hình agent' }));
    expect(onConfigure).toHaveBeenCalledWith(SPECIALIST);
  });

  it('403 cấu hình: hiện danh bạ, không có nút cấu hình, không hiện lỗi', async () => {
    stubDenied();
    renderProfile(SPECIALIST);
    expect(await screen.findByText('Bạn chưa có quyền xem cấu hình agent này.')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Phân tích mẫu' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Xem cấu hình agent' })).not.toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Mở cuộc trò chuyện' })).toBeEnabled();
  });

  it('người chỉ xem (không chạy được agent, can_execute = false): không có nút mở cuộc trò chuyện', async () => {
    stubDenied();
    renderProfile(SPECIALIST, vi.fn(), directoryValue({
      agents: AGENTS.map((agent) => (agent.agent_id === SPECIALIST ? { ...agent, can_execute: false } : agent)) }));
    expect(await screen.findByText('Bạn chưa có quyền xem cấu hình agent này.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Mở cuộc trò chuyện' })).not.toBeInTheDocument();
  });

  it('Spec 168: tắt thông báo ngoài app của agent này (chỉ push/email), bật lại', async () => {
    let muted: string[] = [];
    const stub = stubFetch((url, init) => {
      if (url.endsWith('/api/v1/muted-agents')) {
        if (init?.method === 'PUT') muted = (JSON.parse(String(init.body)) as { agent_ids: string[] }).agent_ids;
        return jsonResponse({ agent_ids: muted, max_muted: 200 });
      }
      return errorResponse(403, 'forbidden', 'Không đủ quyền.');
    });
    renderProfile(SPECIALIST);
    const toggle = await screen.findByRole('switch', { name: 'Thông báo ngoài app' });
    await waitFor(() => expect(toggle).toBeEnabled());
    expect(toggle).toHaveAttribute('aria-checked', 'true');
    fireEvent.click(toggle);
    await waitFor(() => expect(toggle).toHaveAttribute('aria-checked', 'false'));
    await waitFor(() => expect(muted).toEqual([SPECIALIST]));
    fireEvent.click(toggle);
    await waitFor(() => expect(muted).toEqual([]));
    expect(stub.calls.filter((call) => call.method === 'PUT')).toHaveLength(2);
  });

  it('Spec 168: không đọc được danh sách agent đã tắt thì không hiện công tắc', async () => {
    stubDenied();
    renderProfile(SPECIALIST);
    expect(await screen.findByText('Bạn chưa có quyền xem cấu hình agent này.')).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole('switch', { name: 'Thông báo ngoài app' })).not.toBeInTheDocument());
  });

  it('Spec 166: tab Hoạt động đọc /activity lọc agent này, việc được giao ở cuối tab', async () => {
    const calls: string[] = [];
    stubFetch((url) => {
      if (url.includes('/api/v1/activity')) {
        calls.push(url);
        return jsonResponse({ in_progress: [], scheduled: [], completed: [], next_cursor: null });
      }
      return errorResponse(403, 'forbidden', 'Không đủ quyền.');
    });
    renderProfile(SPECIALIST);
    fireEvent.click(screen.getByRole('tab', { name: 'Hoạt động' }));
    expect(await screen.findByText('Không có việc nào đang làm.')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: /Việc được giao \(0\)/ })).toBeInTheDocument();
    expect(calls.some((url) => url.includes(`agent_id=${SPECIALIST}`))).toBe(true);
  });
});
