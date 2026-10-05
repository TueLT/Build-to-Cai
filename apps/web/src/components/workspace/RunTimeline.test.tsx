import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { AgentThreadSummary, RunActivityItem, RunActivityView, RunView } from '../../api/client';
import {
  WorkspaceStreamContext, type ActivityListener, type ReasoningDelta, type ReasoningDeltaListener, type WorkspaceStream,
} from '../../api/useWorkspaceStream';
import { changeLanguage } from '../../i18n';
import { jsonResponse, stubFetch } from '../../test/apiStub';
import { WithDirectory, directoryValue, member } from '../../test/fixtures';
import { RunTimeline, buildTimeline, formatElapsed } from './RunTimeline';

/** Dữ liệu tổng hợp theo Template mẫu `_sample` (cây giống K1); không phải dữ liệu thật. */
const USER = 'user-sample-manager';
const ORCH = 'sample-orchestrator';
const ANALYST = 'stock-analyst';
const READER = 'policy-reader';

function run(overrides: Partial<RunView> & Pick<RunView, 'run_id'>): RunView {
  return { status: 'running', wait_reason: null, wait_id: null, wait_revision: null, proposal_id: null,
    agent_ref: ORCH, child_refs: [], output_refs: [], version: 1, has_debate: false, has_sandbox: false, ...overrides };
}

const at = (seconds: number) => new Date(Date.UTC(2026, 8, 29, 8, 0, seconds)).toISOString();

function item(overrides: Partial<RunActivityItem> & Pick<RunActivityItem, 'step_id' | 'run_id' | 'kind'>): RunActivityItem {
  return { agent_ref: ORCH, status: 'ok', step_no: null, outcome_kind: null, reasoning_requested: false,
    reasoning_summary: null, started_at: at(0), finished_at: at(1), duration_ms: 1000, ...overrides } as RunActivityItem;
}

const ROOT = 'run-root';
const CHILD = 'run-analyst';

/** Run gốc giao việc cho chuyên viên phân tích; chuyên viên gọi read_metrics rồi đang suy nghĩ tiếp. */
function runningView(): RunActivityView {
  return {
    run_id: ROOT, root_run_id: ROOT, items: [
      item({ step_id: `${ROOT}:step:1`, run_id: ROOT, kind: 'model_step', step_no: 1, outcome_kind: 'delegate',
        duration_ms: 4100, tree_steps_used: 1, tree_budget: 48, reasoning_requested: true,
        reasoning_summary: 'Cần số liệu kho-a trước khi tổng hợp.' }),
      item({ step_id: `${ROOT}:delegation:asg_1`, run_id: ROOT, kind: 'delegation', target_agent_ref: ANALYST,
        child_run_id: CHILD, objective_preview: 'Đọc số liệu đơn xuất trễ kho-a', duration_ms: null }),
      item({ step_id: `${CHILD}:step:1`, run_id: CHILD, agent_ref: ANALYST, kind: 'model_step', step_no: 1,
        outcome_kind: 'tool_call', tree_steps_used: 2, tree_budget: 48, reasoning_requested: true }),
      item({ step_id: `${CHILD}:tool:1`, run_id: CHILD, agent_ref: ANALYST, kind: 'tool_call', step_no: 1,
        tool_id: 'read_metrics', args_preview: '{"metric_id":"don-xuat-tre"}', result_chars: 320, duration_ms: 1200 }),
      item({ step_id: `${CHILD}:step:2`, run_id: CHILD, agent_ref: ANALYST, kind: 'model_step', step_no: 2,
        status: 'running', tree_steps_used: 6, tree_budget: 48, reasoning_requested: true, finished_at: null,
        duration_ms: null, started_at: at(20) }),
    ],
  };
}

function fakeStream(status: WorkspaceStream['status'] = 'live') {
  const reasoning = new Set<ReasoningDeltaListener>();
  const activity = new Set<ActivityListener>();
  const value: WorkspaceStream = {
    revision: 0, status, retry: vi.fn(), subscribeAnswerDeltas: () => () => {},
    subscribeReasoningDeltas: (listener) => { reasoning.add(listener); return () => { reasoning.delete(listener); }; },
    subscribeActivity: (listener) => { activity.add(listener); return () => { activity.delete(listener); }; },
  };
  const think = (delta: Partial<ReasoningDelta> & Pick<ReasoningDelta, 'seq' | 'delta'>) => act(() => {
    for (const listener of reasoning) listener({ kind: 'delta', delta: {
      conversation_id: 'conv-1', run_id: CHILD, root_run_id: ROOT, step_no: 2, stream_id: 'st-1', done: false, ...delta,
    } });
  });
  const changed = (rootRunId = ROOT) => act(() => { for (const listener of activity) listener({ kind: 'changed', rootRunId }); });
  return { value, think, changed };
}

const directory = directoryValue({ members: new Map([
  [ORCH, member({ member_id: ORCH, kind: 'agent', display_name: 'Điều phối mẫu' })],
  [ANALYST, member({ member_id: ANALYST, kind: 'agent', display_name: 'Phân tích mẫu' })],
  [READER, member({ member_id: READER, kind: 'agent', display_name: 'Đọc quy định mẫu' })],
]) });

function renderTimeline(root: RunView, runs: Record<string, RunView>, stream = fakeStream()) {
  const utils = render(
    <WorkspaceStreamContext.Provider value={stream.value}>
      <WithDirectory value={directory}><RunTimeline rootRun={root} runs={runs} devUser={USER} /></WithDirectory>
    </WorkspaceStreamContext.Provider>,
  );
  return { ...utils, ...stream };
}

const RUNS = { [ROOT]: run({ run_id: ROOT, status: 'waiting_children', child_refs: [CHILD] }),
  [CHILD]: run({ run_id: CHILD, agent_ref: ANALYST }) };

describe('RunTimeline', () => {
  afterEach(async () => { vi.useRealTimers(); await changeLanguage('vi'); });

  it('Spec 040 (hội thoại chính): chỉ bước của agent gốc; giao việc là một dòng có "Xem trao đổi", bước của agent con không hiện', async () => {
    stubFetch((url) => url.includes(`/runs/${ROOT}/activity`) ? jsonResponse(runningView()) : undefined);
    const onOpenThread = vi.fn();
    const thread = { thread_id: 'asg_1', conversation_id: 'conv-1', child_run_id: CHILD } as AgentThreadSummary;
    render(
      <WorkspaceStreamContext.Provider value={fakeStream().value}>
        <WithDirectory value={directory}>
          <RunTimeline rootRun={RUNS[ROOT]} runs={RUNS} devUser={USER} ownStepsOnly threads={[thread]} onOpenThread={onOpenThread} />
        </WithDirectory>
      </WorkspaceStreamContext.Provider>,
    );
    const summary = await screen.findByTestId('timeline-summary');
    // Agent gốc đang chờ agent con (không phải "Phân tích mẫu · đang suy nghĩ…"); budget vẫn là của cả cây.
    expect(summary).toHaveTextContent(/^Điều phối mẫu · đang giao việc cho Phân tích mẫu · 6 bước$/);
    fireEvent.click(summary);
    const tree = screen.getByRole('list', { name: 'Các bước của yêu cầu' });
    expect(within(tree).getAllByTestId('timeline-step')).toHaveLength(1);
    expect(within(tree).getByText('Giao việc cho Phân tích mẫu')).toBeInTheDocument();
    expect(within(tree).queryByRole('list', { name: 'Phân tích mẫu' })).toBeNull();
    expect(within(tree).queryByTestId('timeline-tool')).toBeNull();
    fireEvent.click(within(tree).getByTestId('timeline-thread-link'));
    expect(onOpenThread).toHaveBeenCalledWith('conv-1', 'asg_1');
  });

  it('mục 4 (05/10): agent con đang chờ người trả lời → dòng tóm tắt nói "chờ", không còn "đang giao việc", kể cả ownStepsOnly', async () => {
    const waiting = { ...RUNS, [CHILD]: run({ run_id: CHILD, agent_ref: ANALYST, status: 'waiting_human', wait_reason: 'input',
      wait_id: 'w1', wait_revision: 1 }) };
    const view = runningView();
    // Bước model của agent con trước đó còn ghi "running"; run của nó đã chờ người nên không được quay như đang chạy.
    stubFetch((url) => url.includes(`/runs/${ROOT}/activity`) ? jsonResponse(view) : undefined);
    render(
      <WorkspaceStreamContext.Provider value={fakeStream().value}>
        <WithDirectory value={directory}>
          <RunTimeline rootRun={waiting[ROOT]} runs={waiting} devUser={USER} ownStepsOnly />
        </WithDirectory>
      </WorkspaceStreamContext.Provider>,
    );
    const summary = await screen.findByTestId('timeline-summary');
    expect(summary).toHaveTextContent(/^Phân tích mẫu · đang chờ/);
    expect(summary).not.toHaveTextContent('đang giao việc');
  });

  it('mục 4: bước model của run đang chờ người không hiện "Đang suy nghĩ…" (không quay như đang chạy)', async () => {
    const waiting = { ...RUNS, [CHILD]: run({ run_id: CHILD, agent_ref: ANALYST, status: 'waiting_human', wait_reason: 'input',
      wait_id: 'w1', wait_revision: 1 }) };
    stubFetch((url) => url.includes(`/runs/${ROOT}/activity`) ? jsonResponse(runningView()) : undefined);
    renderTimeline(waiting[ROOT], waiting);
    fireEvent.click(await screen.findByTestId('timeline-summary'));
    const tree = screen.getByRole('list', { name: 'Các bước của yêu cầu' });
    expect(within(tree).queryByText('Đang suy nghĩ…')).toBeNull();
  });

  it('thu gọn một dòng: agent, việc đang làm, số bước của cây — không có trần (thời lượng chỉ ở tooltip); bấm mở cây đầy đủ', async () => {
    const stub = stubFetch((url) => url.includes(`/runs/${ROOT}/activity`) ? jsonResponse(runningView()) : undefined);
    renderTimeline(RUNS[ROOT], RUNS);
    const summary = await screen.findByTestId('timeline-summary');
    expect(summary).toHaveTextContent(/^Phân tích mẫu · đang suy nghĩ… · 6 bước$/);
    expect(summary.getAttribute('title')).toMatch(/^[\d:]+$/);
    expect(stub.callsTo('/activity')[0].headers['X-Dev-User']).toBe(USER);
    expect(screen.queryByTestId('timeline-tool')).not.toBeInTheDocument();

    fireEvent.click(summary);
    const tree = screen.getByRole('list', { name: 'Các bước của yêu cầu' });
    expect(within(tree).getByText('Đã suy nghĩ 4,1 giây')).toBeInTheDocument();
    expect(within(tree).getByText('Giao việc cho Phân tích mẫu')).toBeInTheDocument();
    const branch = within(tree).getByRole('list', { name: 'Phân tích mẫu' });
    const tool = within(branch).getByTestId('timeline-tool');
    expect(tool).toHaveTextContent('read_metrics');
    expect(tool).toHaveTextContent('{"metric_id":"don-xuat-tre"}');
    expect(within(tool).getByRole('img', { name: 'Xong' })).toHaveTextContent('✓');
    expect(tool).toHaveTextContent('1,2 giây');
    expect(within(branch).getByText('Đang suy nghĩ…')).toBeInTheDocument();
  });

  it('bấm "Đã suy nghĩ" mở tóm tắt đã lưu kèm ghi chú; bấm lại thì đóng', async () => {
    stubFetch((url) => url.includes('/activity') ? jsonResponse(runningView()) : undefined);
    renderTimeline(RUNS[ROOT], RUNS);
    fireEvent.click(await screen.findByTestId('timeline-summary'));
    const thought = screen.getByRole('button', { name: /Đã suy nghĩ 4,1 giây/ });
    fireEvent.click(thought);
    expect(thought).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByTestId('reasoning-summary')).toHaveTextContent('Cần số liệu kho-a trước khi tổng hợp.');
    expect(screen.getByText('Tóm tắt suy nghĩ của agent, có thể không khớp hoàn toàn hành động.')).toBeInTheDocument();
    fireEvent.click(thought);
    expect(screen.queryByTestId('reasoning-summary')).not.toBeInTheDocument();
  });

  it('"Đang suy nghĩ…" mở tóm tắt đang stream; bước xong thì bản đã lưu thay phần tạm', async () => {
    let body = runningView();
    const stub = stubFetch((url) => url.includes('/activity') ? jsonResponse(body) : undefined);
    const { think, changed } = renderTimeline(RUNS[ROOT], RUNS);
    fireEvent.click(await screen.findByTestId('timeline-summary'));
    fireEvent.click(screen.getByRole('button', { name: /Đang suy nghĩ…/ }));
    expect(screen.getByTestId('reasoning-summary')).toHaveTextContent('Chưa có tóm tắt suy nghĩ.');
    think({ seq: 0, delta: 'So sánh ' });
    think({ seq: 1, delta: 'ngưỡng kho-a.' });
    expect(screen.getByTestId('reasoning-summary')).toHaveTextContent('So sánh ngưỡng kho-a.');
    think({ seq: 1, delta: 'khác run', run_id: 'run-khac' });  // bước khác: không trộn

    body = { ...body, items: body.items.map((entry) => entry.step_id === `${CHILD}:step:2` ? {
      ...entry, status: 'ok', outcome_kind: 'final', duration_ms: 2500, finished_at: at(23),
      reasoning_summary: 'So sánh ngưỡng kho-a với quy định.' } : entry) };
    changed();
    await waitFor(() => expect(stub.callsTo('/activity').length).toBeGreaterThan(1));
    // Cùng dòng (đang mở) giờ là bước đã xong: bản đã lưu thay phần tạm.
    const done = await screen.findByRole('button', { name: /Đã suy nghĩ 2,5 giây/ });
    expect(done).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByTestId('reasoning-summary')).toHaveTextContent('So sánh ngưỡng kho-a với quy định.');
  });

  it('CAI_REASONING_SUMMARY=off: chỉ còn chữ, không bấm mở được', async () => {
    const view = runningView();
    view.items = view.items.map((entry) => ({ ...entry, reasoning_requested: false, reasoning_summary: null }));
    stubFetch((url) => url.includes('/activity') ? jsonResponse(view) : undefined);
    renderTimeline(RUNS[ROOT], RUNS);
    fireEvent.click(await screen.findByTestId('timeline-summary'));
    expect(screen.getByText('Đã suy nghĩ 4,1 giây')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^(Đã|Đang) suy nghĩ/ })).not.toBeInTheDocument();
  });

  it('run xong: thu lại "Xem các bước"; tải lại (mount mới) dựng lại đủ từ GET', async () => {
    const view = runningView();
    view.items = view.items.map((entry) => entry.status === 'running'
      ? { ...entry, status: 'ok', outcome_kind: 'final', finished_at: at(62), duration_ms: 3000 } : entry);
    stubFetch((url) => url.includes('/activity') ? jsonResponse(view) : undefined);
    const done = { [ROOT]: run({ run_id: ROOT, status: 'succeeded', child_refs: [CHILD] }),
      [CHILD]: run({ run_id: CHILD, agent_ref: ANALYST, status: 'succeeded' }) };
    const first = renderTimeline(done[ROOT], done);
    expect(await screen.findByTestId('timeline-summary')).toHaveTextContent('Xem các bước · 6 bước');
    expect(screen.getByTestId('timeline-summary')).toHaveAttribute('title', '01:02');
    first.unmount();

    renderTimeline(done[ROOT], done);
    fireEvent.click(await screen.findByTestId('timeline-summary'));
    expect(screen.getByTestId('timeline-summary')).toHaveTextContent('Ẩn các bước');
    expect(screen.getAllByTestId('timeline-step')).toHaveLength(3);
    expect(screen.getByTestId('timeline-tool')).toBeInTheDocument();
  });

  it('token của cả cây nằm ở tooltip của dòng thu gọn, cạnh thời lượng (Spec 036)', async () => {
    const view = runningView();
    view.items = view.items.map((entry) => entry.kind === 'model_step'
      ? { ...entry, tree_tokens_used: 123_400, tree_token_budget: 1_200_000 } : entry);
    stubFetch((url) => url.includes('/activity') ? jsonResponse(view) : undefined);
    renderTimeline(RUNS[ROOT], RUNS);
    const summary = await screen.findByTestId('timeline-summary');
    // Phản hồi #13: không bao giờ hiện trần bước/token.
    expect(summary).toHaveTextContent(/ · 6 bước$/);
    expect(summary.getAttribute('title')).toMatch(/^[\d:]+ · 123k token$/);
  });

  it('kết quả một phần: nhãn lý do dưới dòng thu gọn và cạnh việc giao cho run con dừng sớm (Spec 036)', async () => {
    const view = runningView();
    view.items = view.items.map((entry) => entry.status === 'running'
      ? { ...entry, status: 'ok', outcome_kind: 'final', finished_at: at(62), duration_ms: 3000 } : entry);
    stubFetch((url) => url.includes('/activity') ? jsonResponse(view) : undefined);
    const done = {
      [ROOT]: run({ run_id: ROOT, status: 'succeeded', child_refs: [CHILD],
        partial: { reason: 'budget_exhausted', budget: 'tree_tokens', finished_by: 'model' } }),
      [CHILD]: run({ run_id: CHILD, agent_ref: ANALYST, status: 'succeeded',
        partial: { reason: 'budget_exhausted', budget: 'tree_steps', finished_by: 'platform' } }),
    };
    renderTimeline(done[ROOT], done);
    expect(await screen.findByTestId('timeline-partial'))
      .toHaveTextContent('Dừng sớm do hết ngân sách token — kết quả một phần');
    fireEvent.click(screen.getByTestId('timeline-summary'));
    expect(screen.getByTestId('timeline-child-partial'))
      .toHaveTextContent('Dừng sớm do hết ngân sách bước — kết quả một phần (platform tổng hợp)');
  });

  it.each(['vi', 'en'] as const)('Spec 051: run con chờ provider hiện đúng "API status: down" (%s), giờ thử lại là phần tử riêng', async (language) => {
    await changeLanguage(language);
    const view = runningView();
    view.items = view.items.map((entry): RunActivityItem => entry.status === 'running'
      ? { ...entry, status: 'error', outcome_kind: 'failed', finished_at: at(30), duration_ms: 10000 } : entry);
    stubFetch((url) => url.includes('/activity') ? jsonResponse(view) : undefined);
    const resumeAfter = new Date(Date.UTC(2026, 8, 29, 8, 1, 30)).toISOString();
    const parked = {
      [ROOT]: run({ run_id: ROOT, status: 'waiting_children', child_refs: [CHILD] }),
      [CHILD]: run({ run_id: CHILD, agent_ref: ANALYST, status: 'waiting_human', wait_reason: 'provider_backoff',
        wait_id: `${CHILD}:provider_backoff:1`, wait_revision: 1, resume_after: resumeAfter }),
    };
    renderTimeline(parked[ROOT], parked);
    const summary = await screen.findByTestId('timeline-summary');
    expect(summary).toHaveTextContent('API status: down');
    const retry = screen.getByTestId('provider-retry-at');
    expect(retry).toHaveAttribute('dateTime', resumeAfter);
    expect(summary).not.toContainElement(retry);
  });

  it('Spec 051: run chờ người vẫn là "đang chờ", không phải "API status: down"', async () => {
    stubFetch((url) => url.includes('/activity') ? jsonResponse(runningView()) : undefined);
    const waiting = {
      [ROOT]: run({ run_id: ROOT, status: 'waiting_children', child_refs: [CHILD] }),
      [CHILD]: run({ run_id: CHILD, agent_ref: ANALYST, status: 'waiting_human', wait_reason: 'input',
        wait_id: `${CHILD}:input:1`, wait_revision: 1 }),
    };
    renderTimeline(waiting[ROOT], waiting);
    const summary = await screen.findByTestId('timeline-summary');
    expect(summary).not.toHaveTextContent('API status: down');
    expect(screen.queryByTestId('provider-retry-at')).toBeNull();
  });

  it('Spec 051: kết quả một phần vì dịch vụ model không phản hồi có nhãn riêng', async () => {
    stubFetch((url) => url.includes('/activity') ? jsonResponse(runningView()) : undefined);
    const done = { [ROOT]: run({ run_id: ROOT, status: 'succeeded', child_refs: [CHILD],
      partial: { reason: 'provider_unavailable', budget: null, finished_by: 'platform' } }),
    [CHILD]: run({ run_id: CHILD, agent_ref: ANALYST, status: 'succeeded' }) };
    renderTimeline(done[ROOT], done);
    expect(await screen.findByTestId('timeline-partial'))
      .toHaveTextContent('Dừng sớm do dịch vụ model không phản hồi — kết quả một phần (platform tổng hợp)');
  });

  it('kết quả đầy đủ hoặc run chưa xong: không có nhãn một phần', async () => {
    stubFetch((url) => url.includes('/activity') ? jsonResponse(runningView()) : undefined);
    renderTimeline(RUNS[ROOT], RUNS);
    await screen.findByTestId('timeline-summary');
    expect(screen.queryByTestId('timeline-partial')).not.toBeInTheDocument();
  });

  it('tool có quality_flag xấu hiện ⚠ và cờ; lỗi hiện ✗; sandbox bấm mở code', async () => {
    const view = runningView();
    view.items = [
      ...view.items.slice(0, 3),
      item({ step_id: `${CHILD}:tool:1`, run_id: CHILD, agent_ref: ANALYST, kind: 'tool_call', step_no: 1,
        tool_id: 'get_vehicle_snapshot', args_preview: '{}', status: 'warning', quality_flag: 'stale' }),
      item({ step_id: `${CHILD}:tool:2`, run_id: CHILD, agent_ref: ANALYST, kind: 'tool_call', step_no: 2,
        tool_id: 'get_station', args_preview: '{}', status: 'error' }),
      item({ step_id: `${CHILD}:sandbox:ci_1`, run_id: CHILD, agent_ref: ANALYST, kind: 'sandbox_exec', step_no: 3,
        call_id: 'ci_1', code_line: 'import pandas as pd' }),
    ];
    stubFetch((url) => {
      if (url.includes('/activity')) return jsonResponse(view);
      if (url.includes(`/runs/${CHILD}/sandbox-executions`)) return jsonResponse({ run_id: CHILD, items: [
        { call_id: 'ci_1', source_id: 'sandbox:ci_1', agent_ref: ANALYST, status: 'completed',
          code: 'import pandas as pd\nprint(1)', outputs: [{ type: 'logs', logs: '1' }], files: [], produced_files: [],
          duration_ms: 900, created_at: at(5), withheld: false }] });
      return undefined;
    });
    renderTimeline(RUNS[ROOT], RUNS);
    fireEvent.click(await screen.findByTestId('timeline-summary'));
    const [warning, error] = screen.getAllByTestId('timeline-tool');
    expect(within(warning).getByRole('img', { name: 'Xong, dữ liệu cần lưu ý' })).toHaveTextContent('⚠');
    expect(warning).toHaveTextContent('quality_flag: stale');
    expect(within(error).getByRole('img', { name: 'Lỗi' })).toHaveTextContent('✗');
    fireEvent.click(within(screen.getByTestId('timeline-sandbox')).getByRole('button'));
    expect(await screen.findByTestId('timeline-sandbox-code')).toHaveTextContent('print(1)');
  });

  it('SSE không sống: đọc lại theo nhịp polling khi run còn chạy', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const stub = stubFetch((url) => url.includes('/activity') ? jsonResponse(runningView()) : undefined);
    renderTimeline(RUNS[ROOT], RUNS, fakeStream('fallback'));
    await screen.findByTestId('timeline-summary');
    const before = stub.callsTo('/activity').length;
    await act(async () => { await vi.advanceTimersByTimeAsync(10_000); });
    expect(stub.callsTo('/activity').length).toBeGreaterThan(before);
  });

  it('không có bước nào hoặc không đọc được: không vẽ gì', async () => {
    const stub = stubFetch(() => undefined);  // 404
    renderTimeline(RUNS[ROOT], RUNS);
    await waitFor(() => expect(stub.callsTo('/activity')).toHaveLength(1));
    expect(screen.queryByTestId('timeline-summary')).not.toBeInTheDocument();
  });

  it('buildTimeline treo run con dưới dòng giao việc; formatElapsed', () => {
    const tree = buildTimeline(runningView().items, ROOT);
    expect(tree.map((node) => node.item.kind)).toEqual(['model_step', 'delegation']);
    expect(tree[1].children.map((node) => node.item.step_id)).toEqual([`${CHILD}:step:1`, `${CHILD}:tool:1`, `${CHILD}:step:2`]);
    expect(formatElapsed(23_500)).toBe('00:23');
    expect(formatElapsed(3_723_000)).toBe('1:02:03');
  });
});
