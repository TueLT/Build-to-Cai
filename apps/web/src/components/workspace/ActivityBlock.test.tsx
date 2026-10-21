import { act, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { AgentThreadSummary, RunActivityItem, RunView } from '../../api/client';
import { WithDirectory, MANAGER, task } from '../../test/fixtures';
import { jsonResponse, stubFetch } from '../../test/apiStub';
import { ActivityBlock } from './ActivityBlock';
import { WorkspaceStreamContext, type PlanDraftingEvent } from '../../api/useWorkspaceStream';

/** Spec 054 §3: dòng thu gọn = mục đang chạy sâu nhất; checklist mỗi agent con đang chạy một dòng. Dữ liệu tổng hợp. */
const ROOT = 'sample-orchestrator';
const CHILD = 'stock-analyst';
const at = (second: number) => new Date(Date.UTC(2026, 9, 3, 8, 0, second)).toISOString();

function run(overrides: Partial<RunView>): RunView {
  return {
    run_id: 'run-1', status: 'running', wait_reason: null, wait_id: null, wait_revision: null, proposal_id: null,
    agent_ref: ROOT, child_refs: [], output_refs: [], version: 1, has_debate: false, ...overrides,
  } as RunView;
}

function item(overrides: Partial<RunActivityItem> & Pick<RunActivityItem, 'step_id' | 'run_id' | 'kind'>): RunActivityItem {
  return { agent_ref: ROOT, status: 'ok', step_no: 1, outcome_kind: null, reasoning_requested: false,
    reasoning_summary: null, started_at: at(0), finished_at: at(1), duration_ms: 1000, ...overrides } as RunActivityItem;
}

const RUNS = {
  'run-1': run({ status: 'waiting_children', child_refs: ['run-a'], has_plan: true }),
  'run-a': run({ run_id: 'run-a', agent_ref: CHILD, status: 'running' }),
};
const ITEMS = [
  item({ step_id: 'run-1:step:1', run_id: 'run-1', kind: 'model_step', outcome_kind: 'delegate' }),
  item({ step_id: 'run-a:step:1', run_id: 'run-a', kind: 'model_step', agent_ref: CHILD, started_at: at(2) }),
  item({ step_id: 'run-a:tool:1', run_id: 'run-a', kind: 'tool_call', agent_ref: CHILD, status: 'running',
    tool_id: 'fixture-db.export_rows', args_preview: '{"window":"04-06"}', activity_label: 'gọi export_rows 04-06',
    started_at: at(3), finished_at: null }),
];
const THREAD = {
  thread_id: 'asg-a', conversation_id: 'conv-1', parent_thread_id: null, depth: 0, root_run_id: 'run-1',
  request_id: 'req-1', parent_run_id: 'run-1', child_run_id: 'run-a', from_agent_ref: ROOT, to_agent_ref: CHILD,
  objective_preview: 'Xuất trạng thái cổng 04–06h', status: 'working', wait_reason: null, message_count: 0,
  created_at: at(1), updated_at: at(3), with_state: 'working', with_ref: CHILD, result_preview: null,
  plan_step: { step_id: 's2', number: 2, title: 'Xuất trạng thái' },
} as AgentThreadSummary;
const PLAN = {
  run_id: 'run-1', agent_ref: ROOT, plan_id: 'run-1:plan', status: 'approved', pending: null, pending_decision: null,
  approved: { revision: 1, title: 'Tìm nguyên nhân', scope: '', edited: false, approval: 'human', diff: null,
    assumptions: [], open_questions: [], steps: ['s1', 's2', 's3', 's4'].map((id, index) => ({
      step_id: id, number: index + 1, title: `Bước ${id}`, agent_ref: CHILD, expected_output: '',
      status: index === 0 ? 'done' : index === 1 ? 'in_progress' : 'pending' })) },
  decisions: [], updated_at: at(3),
};

function block(runs: Record<string, RunView>, extra: Partial<React.ComponentProps<typeof ActivityBlock>> = {}) {
  return render(
    <WithDirectory>
      <ActivityBlock rootRun={runs['run-1']} runs={runs} onOpenApproval={vi.fn()} viewer={MANAGER} threads={[THREAD]}
        {...extra} />
    </WithDirectory>,
  );
}

afterEach(() => vi.unstubAllGlobals());

describe('ActivityBlock — trạng thái sống (Spec 054 §3)', () => {
  it('thu gọn: "Bước n/N · Đang chờ <con>" (mục C) — không lặp bước đang chạy của agent con, không số bước', async () => {
    stubFetch((url) => (url.includes('/runs/run-1/activity') ? jsonResponse({ run_id: 'run-1', root_run_id: 'run-1', items: ITEMS })
      : url.includes('/runs/run-1/plan') ? jsonResponse(PLAN) : undefined));
    block(RUNS);
    await waitFor(() => expect(screen.getByTestId('activity-title'))
      .toHaveTextContent(/^Bước 2\/4 · Đang chờ Phân tích mẫu$/));
    // Vòng quay chỉ khi agent đang làm.
    expect(screen.getByTestId('activity-summary').querySelector('.working-dot')).not.toBeNull();
    expect(screen.getByTestId('activity-title')).not.toHaveTextContent('export_rows');
  });

  it('đang chạy: "Đang <việc bằng lời thường>" (không số bước, không tên tool); không mở ra (Spec 062 D21)', async () => {
    const own = [
      item({ step_id: 'run-1:tool:1', run_id: 'run-1', kind: 'tool_call', tool_id: 'drive.search' }),
      item({ step_id: 'run-1:tool:2', run_id: 'run-1', kind: 'tool_call', status: 'running', tool_id: 'fleet.rows',
        finished_at: null }),
    ];
    stubFetch((url) => (url.includes('/runs/run-1/activity')
      ? jsonResponse({ run_id: 'run-1', root_run_id: 'run-1', items: own }) : undefined));
    const running = { 'run-1': run({ status: 'running' }) };
    block(running, { threads: [] });
    await waitFor(() => expect(screen.getByTestId('activity-title')).toHaveTextContent(/^Đang đọc dữ liệu$/));
    expect(screen.getByTestId('activity-summary')).not.toHaveAttribute('aria-expanded');
    expect(screen.queryByTestId('activity-note')).toBeNull();
  });

  it('Spec 062 (D19): trong luồng có vết (`traced`) dòng lượt không lặp tool đang chạy; `items` đọc sẵn thì không tự đọc', () => {
    const stub = stubFetch(() => undefined);
    const own = [item({ step_id: 'run-1:tool:1', run_id: 'run-1', kind: 'tool_call', status: 'running', tool_id: 'fleet.rows',
      finished_at: null })];
    const running = { 'run-1': run({ status: 'running' }) };
    block(running, { threads: [], traced: true, items: own, strip: {} });
    expect(screen.getByTestId('live-turn')).toHaveTextContent(/^Điều phối mẫuđang làm$/);
    expect(stub.callsTo('/activity')).toHaveLength(0);
  });

  it('chờ người: không đọc dòng hoạt động, dòng thu gọn nói chờ ai', () => {
    const stub = stubFetch(() => undefined);
    const waiting = { 'run-1': run({ status: 'waiting_human', wait_reason: 'approval', wait_id: 'p', wait_revision: 1,
      proposal_id: 'p' }) };
    block(waiting, { threads: [] });
    expect(screen.getByTestId('activity-title')).toHaveTextContent('Chờ bạn duyệt đề xuất');
    expect(stub.callsTo('/activity')).toHaveLength(0);
    // Chờ người: đồng hồ tĩnh, không vòng quay.
    expect(screen.getByTestId('activity-summary').querySelector('.working-dot')).toBeNull();
  });

  it('phản hồi #13: agent hỏi người → "Đang chờ bạn trả lời" / "Đang chờ <tên> trả lời" (người được hỏi hoặc requester)', () => {
    stubFetch(() => undefined);
    const asking = (addressee: string | null) => ({ 'run-1': run({ status: 'waiting_human', wait_reason: 'input',
      wait_id: 'w', wait_revision: 1, wait_addressee: addressee }) });
    const { unmount } = block(asking(null), { threads: [], requester: MANAGER });
    expect(screen.getByTestId('activity-title')).toHaveTextContent('Đang chờ bạn trả lời');
    unmount();
    block(asking('user-sample-reviewer-1'), { threads: [], requester: MANAGER });
    expect(screen.getByTestId('activity-title')).toHaveTextContent('Đang chờ Chuyên viên rà soát 1 trả lời');
  });

  it('Spec 062 (D21): đoạn đã kết thúc và lượt đã xong không có dòng lượt (không còn "Chi tiết công việc")', async () => {
    const own = [
      item({ step_id: 'run-1:delegation:a', run_id: 'run-1', kind: 'delegation', target_agent_ref: CHILD }),
      item({ step_id: 'run-1:tool:1', run_id: 'run-1', kind: 'tool_call', tool_id: 'knowledge_search' }),
    ];
    const stub = stubFetch((url) => (url.includes('/runs/run-1/activity')
      ? jsonResponse({ run_id: 'run-1', root_run_id: 'run-1', items: own }) : undefined));
    const ended = block(RUNS, { current: false });
    expect(ended.container.querySelector('[data-testid="turn-line"]')).toBeNull();
    ended.unmount();
    const done = { 'run-1': run({ status: 'succeeded' }) };
    const { container } = block(done, { threads: [] });
    await waitFor(() => expect(stub.callsTo('/runs/run-1/activity')).toHaveLength(1));
    expect(container.querySelector('[data-testid="turn-line"]')).toBeNull();
    expect(screen.queryByText(/Chi tiết công việc/)).toBeNull();
  });

  it('lượt lỗi: dòng "✕ Lỗi · <việc đã làm>" (không mở ra)', () => {
    stubFetch(() => undefined);
    block({ 'run-1': run({ status: 'failed' }) });
    expect(screen.getByTestId('activity-summary')).toHaveAttribute('data-tone', 'failed');
    expect(screen.getByTestId('activity-title')).toHaveTextContent(/^Lỗi · đã giao 1 việc cho Phân tích mẫu$/);
  });

  it('mục G: dạng dải "đang làm" — "<agent> đang làm cho <người> · chờ <con>" (không thời lượng — 07/10)', async () => {
    stubFetch((url) => (url.includes('/runs/run-1/activity') ? jsonResponse({ run_id: 'run-1', root_run_id: 'run-1', items: ITEMS })
      : url.includes('/runs/run-1/plan') ? jsonResponse({ ...PLAN, approved: null }) : undefined));
    vi.useFakeTimers({ shouldAdvanceTime: true, now: new Date(Date.UTC(2026, 9, 3, 8, 2, 30)) });
    try {
      block(RUNS, { strip: { requesterName: 'QX' } });
      await waitFor(() => expect(screen.getByTestId('live-turn')).toHaveTextContent(
        'Điều phối mẫuđang làm cho QX·chờ Phân tích mẫu'));
    } finally {
      vi.useRealTimers();
    }
  });

  it('phản hồi #3: việc giao cho người chưa nhận — đồng hồ tĩnh "Đang chờ <tên> nhận", không vòng quay', () => {
    stubFetch(() => undefined);
    const waiting = { 'run-1': run({ status: 'waiting_human', wait_reason: 'approval', wait_id: 'p', wait_revision: 1,
      proposal_id: 'p' }) };
    block(waiting, { threads: [], tasks: [task({ task_id: 't-1', source_run_id: 'run-1', objective: 'Bàn giao 4 xe' })] });
    const row = screen.getByText(/Bàn giao 4 xe/);
    expect(row).toHaveTextContent('Đang chờ Chuyên viên rà soát 1 nhận · Bàn giao 4 xe');
    expect(row.closest('button')!.querySelector('.working-dot')).toBeNull();
  });
});

describe('Spec 062 §3 (D3): "Đang xem yêu cầu…" → "Đang lập kế hoạch…" + các bước hiện dần', () => {
  it('chưa có hoạt động: "Đang xem yêu cầu…"; frame plan.drafting của đúng run → "Đang lập kế hoạch…" và các bước', async () => {
    stubFetch(() => undefined);
    const listeners = new Set<(event: PlanDraftingEvent) => void>();
    const stream = { revision: 0, status: 'live' as const, retry: vi.fn(), subscribeAnswerDeltas: () => () => {},
      subscribeReasoningDeltas: () => () => {}, subscribeActivity: () => () => {}, subscribeTyping: () => () => {},
      subscribePlanDrafting: (listener: (event: PlanDraftingEvent) => void) => {
        listeners.add(listener);
        return () => { listeners.delete(listener); };
      }, subscribeNotifications: () => () => {} };
    const fresh = { 'run-1': run({ status: 'running', has_plan: false }) };
    render(
      <WorkspaceStreamContext.Provider value={stream}>
        <WithDirectory>
          <ActivityBlock rootRun={fresh['run-1']} runs={fresh} onOpenApproval={vi.fn()} viewer={MANAGER} threads={[]} />
        </WithDirectory>
      </WorkspaceStreamContext.Provider>,
    );
    expect(screen.getByTestId('activity-title')).toHaveTextContent('Đang xem yêu cầu…');
    const push = (runId: string, steps: string[]) => act(() => {
      listeners.forEach((listener) => listener({ kind: 'drafting', frame: { conversation_id: 'c', run_id: runId, steps } }));
    });
    push('run-khac', ['Không phải run này']);
    expect(screen.queryByTestId('plan-drafting')).toBeNull();
    push('run-1', ['Kiểm tra xe', 'Lập lịch ca']);
    expect(screen.getByTestId('activity-title')).toHaveTextContent('Đang lập kế hoạch…');
    expect(within(screen.getByTestId('plan-drafting')).getAllByRole('listitem').map((li) => li.textContent))
      .toEqual(['1.Kiểm tra xe', '2.Lập lịch ca']);
  });
});
