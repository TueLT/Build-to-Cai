import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { AgentThreadSummary, RunActivityItem, RunView } from '../../api/client';
import { WithDirectory, MANAGER } from '../../test/fixtures';
import { jsonResponse, stubFetch } from '../../test/apiStub';
import { ActivityBlock } from './ActivityBlock';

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
  const onToggle = vi.fn();
  const utils = render(
    <WithDirectory>
      <ActivityBlock rootRun={runs['run-1']} runs={runs} onOpenApproval={vi.fn()} viewer={MANAGER} expanded={false}
        onToggle={onToggle} threads={[THREAD]} {...extra} />
    </WithDirectory>,
  );
  return { ...utils, onToggle };
}

afterEach(() => vi.unstubAllGlobals());

describe('ActivityBlock — trạng thái sống (Spec 054 §3)', () => {
  it('thu gọn: "<agent gốc> · Bước n/N · n/N việc xong" — U-05: không lặp bước đang chạy của agent con (đã ở dòng việc)', async () => {
    stubFetch((url) => (url.includes('/runs/run-1/activity') ? jsonResponse({ run_id: 'run-1', root_run_id: 'run-1', items: ITEMS })
      : url.includes('/runs/run-1/plan') ? jsonResponse(PLAN) : undefined));
    block(RUNS);
    await waitFor(() => expect(screen.getByTestId('activity-title'))
      .toHaveTextContent('Điều phối mẫu · Bước 2/4 · 0/1 việc xong'));
    expect(screen.getByTestId('activity-title')).not.toHaveTextContent('export_rows');
  });

  it('đang chạy có câu tiến độ: "<agent> · <câu mới nhất> · N bước"; mở ra thấy từng câu', async () => {
    const own = [
      item({ step_id: 'run-1:tool:1', run_id: 'run-1', kind: 'tool_call', tool_id: 'drive.search' }),
      item({ step_id: 'run-1:tool:2', run_id: 'run-1', kind: 'tool_call', status: 'running', tool_id: 'fleet.rows',
        finished_at: null }),
    ];
    stubFetch((url) => (url.includes('/runs/run-1/activity')
      ? jsonResponse({ run_id: 'run-1', root_run_id: 'run-1', items: own }) : undefined));
    const note = (n: number, text: string) => ({ message_id: `msg:run-1:progress:${n}`, conversation_id: 'conv-1',
      author_ref: ROOT, kind: 'progress', text, sequence: n, created_at: at(n), source_refs: [], run_id: 'run-1' }) as never;
    const running = { 'run-1': run({ status: 'running' }) };
    const { rerender } = render(
      <WithDirectory>
        <ActivityBlock rootRun={running['run-1']} runs={running} onOpenApproval={vi.fn()} viewer={MANAGER}
          expanded={false} onToggle={vi.fn()} notes={[note(1, 'Đang tìm sheet'), note(2, 'Đã thấy 3 xe')]} />
      </WithDirectory>,
    );
    await waitFor(() => expect(screen.getByTestId('activity-title')).toHaveTextContent('Điều phối mẫu · Đã thấy 3 xe · 2 bước'));
    expect(screen.queryByTestId('activity-note')).toBeNull();
    rerender(
      <WithDirectory>
        <ActivityBlock rootRun={running['run-1']} runs={running} onOpenApproval={vi.fn()} viewer={MANAGER}
          expanded onToggle={vi.fn()} notes={[note(1, 'Đang tìm sheet'), note(2, 'Đã thấy 3 xe')]} />
      </WithDirectory>,
    );
    expect(screen.getAllByTestId('activity-note').map((node) => node.textContent)).toEqual(['⎿Đang tìm sheet', '⎿Đã thấy 3 xe']);
  });

  it('mở ra: các bước kế hoạch có trạng thái; Spec 055: không còn liệt kê agent con (dòng việc riêng)', async () => {
    stubFetch((url) => (url.includes('/runs/run-1/activity') ? jsonResponse({ run_id: 'run-1', root_run_id: 'run-1', items: ITEMS })
      : url.includes('/runs/run-1/plan') ? jsonResponse(PLAN) : undefined));
    render(
      <WithDirectory>
        <ActivityBlock rootRun={RUNS['run-1']} runs={RUNS} onOpenApproval={vi.fn()} viewer={MANAGER} expanded
          onToggle={vi.fn()} threads={[THREAD]} />
      </WithDirectory>,
    );
    const plan = await screen.findByTestId('activity-plan');
    expect(within(plan).getAllByTestId('plan-progress-step')).toHaveLength(4);
    expect(screen.queryByTestId('running-child')).toBeNull();
    expect(screen.queryByText('Xuất trạng thái cổng 04–06h')).toBeNull();
  });

  it('chờ người: không đọc dòng hoạt động, dòng thu gọn nói chờ ai', () => {
    const stub = stubFetch(() => undefined);
    const waiting = { 'run-1': run({ status: 'waiting_human', wait_reason: 'approval', wait_id: 'p', wait_revision: 1,
      proposal_id: 'p' }) };
    block(waiting, { threads: [] });
    expect(screen.getByTestId('activity-title')).toHaveTextContent('Chờ bạn duyệt đề xuất');
    expect(stub.callsTo('/activity')).toHaveLength(0);
  });

  it('khối của đoạn đã kết thúc: tóm tắt tĩnh, không nút hành động, không đọc gì', () => {
    const stub = stubFetch(() => undefined);
    const { onToggle } = block(RUNS, { current: false });
    expect(screen.getByTestId('activity-title')).toHaveTextContent('Điều phối mẫu · đã làm đến đây');
    expect(screen.queryByRole('button', { name: 'Mở phiếu duyệt' })).toBeNull();
    expect(stub.calls).toHaveLength(0);
    fireEvent.click(screen.getByTestId('activity-summary'));
    expect(onToggle).toHaveBeenCalled();
  });
});
