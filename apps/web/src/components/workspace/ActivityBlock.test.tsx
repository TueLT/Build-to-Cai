import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { AgentThreadSummary, RunActivityItem, RunView } from '../../api/client';
import { WithDirectory, MANAGER, task } from '../../test/fixtures';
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
  it('thu gọn: "Bước n/N · Đang chờ <con>" (mục C) — không lặp bước đang chạy của agent con, không số bước', async () => {
    stubFetch((url) => (url.includes('/runs/run-1/activity') ? jsonResponse({ run_id: 'run-1', root_run_id: 'run-1', items: ITEMS })
      : url.includes('/runs/run-1/plan') ? jsonResponse(PLAN) : undefined));
    block(RUNS);
    await waitFor(() => expect(screen.getByTestId('activity-title'))
      .toHaveTextContent(/^Bước 2\/4 · Đang chờ Phân tích mẫu$/));
    // Vòng quay chỉ khi agent đang làm.
    expect(screen.getByTestId('activity-summary').querySelector('.spin')).not.toBeNull();
    expect(screen.getByTestId('activity-title')).not.toHaveTextContent('export_rows');
  });

  it('đang chạy: "Đang <việc bằng lời thường>" (không số bước, không tên tool); mở ra thấy từng câu tiến độ', async () => {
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
    await waitFor(() => expect(screen.getByTestId('activity-title')).toHaveTextContent(/^Đang đọc dữ liệu$/));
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
    // Chờ người: đồng hồ tĩnh, không vòng quay.
    expect(screen.getByTestId('activity-summary').querySelector('.spin')).toBeNull();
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

  it('khối của đoạn đã kết thúc: "Chi tiết công việc", câu tóm tắt việc đã làm ở tooltip, không nút hành động', () => {
    stubFetch(() => undefined);
    const { onToggle, unmount } = block(RUNS, { current: false });
    // Dòng ngắn (user yêu cầu 06/10); câu "Đã giao …" (giao việc theo assignment của đoạn) ở tooltip.
    expect(screen.getByTestId('activity-title')).toHaveTextContent(/^Chi tiết công việc$/);
    expect(screen.getByTestId('activity-summary')).toHaveAttribute('title', 'Đã giao 1 việc cho Phân tích mẫu');
    // Không chỉ nằm trong `title`: câu tóm tắt là mô tả của nút (aria-describedby) cho screen reader.
    expect(screen.getByTestId('activity-summary')).toHaveAccessibleDescription('Đã giao 1 việc cho Phân tích mẫu');
    expect(screen.queryByRole('button', { name: 'Mở yêu cầu duyệt' })).toBeNull();
    fireEvent.click(screen.getByTestId('activity-summary'));
    expect(onToggle).toHaveBeenCalled();
    unmount();
    // Đoạn kết thúc bằng câu hỏi người: "… · hỏi bạn".
    block(RUNS, { current: false, endedAsking: MANAGER });
    expect(screen.getByTestId('activity-summary')).toHaveAttribute('title', 'Đã giao 1 việc cho Phân tích mẫu · hỏi bạn');
  });

  it('mục C: lượt xong là "Chi tiết công việc"; tooltip nói việc đã làm bằng lời — giao việc, tra tài liệu, đọc dữ liệu, chạy phép tính · thời lượng', async () => {
    const own = [
      item({ step_id: 'run-1:delegation:a', run_id: 'run-1', kind: 'delegation', target_agent_ref: CHILD }),
      item({ step_id: 'run-1:tool:1', run_id: 'run-1', kind: 'tool_call', tool_id: 'retrieve_evidence' }),
      item({ step_id: 'run-1:tool:2', run_id: 'run-1', kind: 'tool_call', tool_id: 'fleet_db.export_tinh_trang_xe' }),
      item({ step_id: 'run-1:tool:3', run_id: 'run-1', kind: 'tool_call', tool_id: 'read_metrics' }),
      item({ step_id: 'run-1:sandbox:1', run_id: 'run-1', kind: 'sandbox_exec', call_id: 'ci_1' }),
      // Bước của agent con không tính vào lượt của agent gốc.
      item({ step_id: 'run-a:tool:1', run_id: 'run-a', kind: 'tool_call', tool_id: 'retrieve_evidence', agent_ref: CHILD }),
    ];
    stubFetch((url) => (url.includes('/runs/run-1/activity')
      ? jsonResponse({ run_id: 'run-1', root_run_id: 'run-1', items: own }) : undefined));
    const done = { 'run-1': run({ status: 'succeeded' }) };
    block(done, { threads: [], span: { from: at(0), to: new Date(Date.UTC(2026, 9, 3, 8, 4, 15)).toISOString() } });
    await waitFor(() => expect(screen.getByTestId('activity-summary')).toHaveAttribute('title',
      'Đã giao 1 việc cho Phân tích mẫu · tra 1 tài liệu · đọc dữ liệu 2 lần · chạy phép tính 1 lần · 4 phút'));
    expect(screen.getByTestId('activity-title')).toHaveTextContent(/^Chi tiết công việc$/);
    expect(screen.getByTestId('activity-summary')).toHaveAttribute('data-tone', 'answered');
    // Không bao giờ nói số bước hay giới hạn bước.
    expect(screen.getByTestId('activity-title')).not.toHaveTextContent(/bước/);
  });

  it('mục B: lượt trò chuyện xong (không tool, không giao việc, không đề xuất) → không có dòng lượt; mở "Xem các bước" thì vẫn có', async () => {
    const own = [item({ step_id: 'run-1:step:1', run_id: 'run-1', kind: 'model_step', outcome_kind: 'final' })];
    const stub = stubFetch((url) => (url.includes('/runs/run-1/activity')
      ? jsonResponse({ run_id: 'run-1', root_run_id: 'run-1', items: own }) : undefined));
    const done = { 'run-1': run({ status: 'succeeded' }) };
    const { container, unmount } = block(done, { threads: [] });
    await waitFor(() => expect(stub.callsTo('/runs/run-1/activity')).toHaveLength(1));
    expect(container.querySelector('[data-testid="turn-line"]')).toBeNull();
    unmount();
    block(done, { threads: [], expanded: true });
    expect(screen.getByTestId('turn-line')).toBeInTheDocument();
    // Có bằng chứng ngoài dòng hoạt động (vd câu trả lời có nguồn, phiếu duyệt) → không phải trò chuyện.
    block(done, { threads: [], evidence: true });
    expect(screen.getAllByTestId('turn-line').length).toBeGreaterThanOrEqual(2);
  });

  it('mục G: dạng dải "đang làm" — "<agent> đang làm cho <người> · chờ <con>" (không thời lượng — 07/10)', async () => {
    stubFetch((url) => (url.includes('/runs/run-1/activity') ? jsonResponse({ run_id: 'run-1', root_run_id: 'run-1', items: ITEMS })
      : url.includes('/runs/run-1/plan') ? jsonResponse({ ...PLAN, approved: null }) : undefined));
    vi.useFakeTimers({ shouldAdvanceTime: true, now: new Date(Date.UTC(2026, 9, 3, 8, 2, 30)) });
    try {
      block(RUNS, { strip: { requesterName: 'QX' }, span: { from: at(0), to: at(3) } });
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
    expect(row.closest('button')!.querySelector('.animate-spin, .spin')).toBeNull();
  });
});
