import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { AgentThreadSummary, RunActivityItem, RunView } from '../../api/client';
import { WithDirectory, MANAGER } from '../../test/fixtures';
import { jsonResponse, stubFetch } from '../../test/apiStub';
import { TaskLine } from './InlineAgentThread';
import { requesterPalette } from './RequesterChips';
import { memberTone } from './RoomParts';

/** Spec 055 §3: dòng việc "● A01 → @A02 · <objective>" + dòng phụ trạng thái sống. Dữ liệu tổng hợp. */
const ROOT = 'sample-orchestrator';
const CHILD = 'stock-analyst';
const OTHER = 'user-sample-reviewer';
const at = (second: number) => new Date(Date.UTC(2026, 9, 4, 8, 0, second)).toISOString();

function run(overrides: Partial<RunView>): RunView {
  return { run_id: 'run-a', status: 'running', wait_reason: null, wait_id: null, wait_revision: null, proposal_id: null,
    agent_ref: CHILD, child_refs: [], output_refs: [], version: 1, has_debate: false, ...overrides } as RunView;
}

const THREAD = {
  thread_id: 'asg-a', conversation_id: 'conv-1', parent_thread_id: null, depth: 0, root_run_id: 'run-1',
  request_id: 'req-1', parent_run_id: 'run-1', child_run_id: 'run-a', from_agent_ref: ROOT, to_agent_ref: CHILD,
  objective_preview: 'Tìm số xe có mặt sáng nay', status: 'working', wait_reason: null, message_count: 0,
  created_at: at(0), updated_at: at(3), with_state: 'working', with_ref: CHILD, result_preview: null, requester_ref: MANAGER,
} as AgentThreadSummary;

const step = (overrides: Partial<RunActivityItem> & Pick<RunActivityItem, 'step_id' | 'kind'>) => ({
  run_id: 'run-a', agent_ref: CHILD, status: 'ok', step_no: 1, outcome_kind: null, reasoning_requested: false,
  reasoning_summary: null, started_at: at(1), finished_at: at(2), duration_ms: 1000, ...overrides }) as RunActivityItem;

function line(thread: AgentThreadSummary, runs: Record<string, RunView>, palette = requesterPalette([], [thread])) {
  const onOpen = vi.fn();
  render(<WithDirectory><TaskLine thread={thread} runs={runs} viewer={MANAGER} palette={palette} onOpen={onOpen} /></WithDirectory>);
  return onOpen;
}

afterEach(() => vi.unstubAllGlobals());

describe('TaskLine (Spec 055 §3)', () => {
  it('đang chạy: "⎿ đang chạy · <tool hiện tại> · N bước" từ dòng hoạt động của run con; bấm mở khung việc', async () => {
    stubFetch((url) => (url.includes('/runs/run-1/activity') ? jsonResponse({ run_id: 'run-1', root_run_id: 'run-1', items: [
      step({ step_id: 'run-a:tool:1', kind: 'tool_call', tool_id: 'drive.search', activity_label: 'tìm sheet đội xe' }),
      step({ step_id: 'run-a:tool:2', kind: 'tool_call', status: 'running', tool_id: 'fleet.rows',
        activity_label: 'đọc bảng dữ liệu đội xe', started_at: at(2), finished_at: null }),
    ] }) : undefined));
    const onOpen = line(THREAD, { 'run-a': run({}) });
    expect(screen.getByTestId('task-head')).toHaveTextContent('Điều phối mẫu → @Phân tích mẫu');
    expect(screen.getByTestId('task-line')).toHaveTextContent('Tìm số xe có mặt sáng nay');
    await waitFor(() => expect(screen.getByTestId('task-status'))
      .toHaveTextContent('đang chạy · đọc bảng dữ liệu đội xe · 2 bước'));
    // Hội thoại một requester: không chip, không huy hiệu.
    expect(screen.queryByTestId('requester-chip')).toBeNull();
    expect(screen.queryByTestId('requester-badge')).toBeNull();
    fireEvent.click(within(screen.getByTestId('task-line')).getByRole('button'));
    expect(onOpen).toHaveBeenCalledWith(THREAD);
  });

  it('run con chờ provider: "⎿ API status: down" + giờ thử lại; không đọc dòng hoạt động', () => {
    const stub = stubFetch(() => undefined);
    line(THREAD, { 'run-a': run({ status: 'waiting_human', wait_reason: 'provider_backoff', wait_id: 'w', wait_revision: 1,
      resume_after: at(30) }) });
    expect(within(screen.getByTestId('task-status')).getByTestId('provider-down')).toHaveTextContent('API status: down');
    expect(stub.callsTo('/activity')).toHaveLength(0);
  });

  it('xong: "⎿ Xong · <câu đầu kết quả> · thời lượng"; lỗi: "Không hoàn thành"', () => {
    stubFetch(() => undefined);
    line({ ...THREAD, status: 'done', with_state: 'done', with_ref: null, updated_at: at(42),
      result_preview: '**Có 112/136 xe.** Chi tiết theo khu.' }, {});
    expect(screen.getByTestId('task-status')).toHaveTextContent('⎿Xong · Có 112/136 xe · 42s');
  });

  it('phòng nhiều người: không còn chip "cho <Người>" (viền màu requester bao dòng ở luồng chính); huy hiệu chữ đầu tên trên avatar agent đang làm', () => {
    stubFetch(() => undefined);
    const other = { ...THREAD, thread_id: 'asg-b', requester_ref: OTHER };
    line(THREAD, { 'run-a': run({ status: 'waiting_human', wait_reason: 'input', wait_id: 'w', wait_revision: 1 }) },
      requesterPalette([], [THREAD, other], { room: true }));
    expect(screen.queryByTestId('requester-chip')).toBeNull();
    expect(screen.getByTestId('requester-badge')).toHaveTextContent('TK');
  });

  it('màu huy hiệu là màu thành viên phòng (`color_index`, Spec 055 §6)', () => {
    stubFetch(() => undefined);
    const members = [{ principal_id: MANAGER, display_name: 'Trưởng vận hành kho', color_index: 5 }];
    line(THREAD, { 'run-a': run({ status: 'running' }) },
      requesterPalette([], [THREAD], { room: true, members: members as never }));
    const badge = screen.getByTestId('requester-badge');
    const probe = document.createElement('span');
    probe.style.background = memberTone(5).color;
    expect(badge.style.background).toBe(probe.style.background);
    expect(memberTone(5).hue).toBe(185);
  });

  it('"A01 → @A02": @A02 là @nhắc theo màu avatar của agent', () => {
    stubFetch(() => undefined);
    line({ ...THREAD, status: 'done', with_state: 'done', with_ref: null }, {});
    const mention = within(screen.getByTestId('task-head')).getByTestId('mention');
    expect(mention).toHaveTextContent('@Phân tích mẫu');
    expect(mention).toHaveAttribute('data-mention', `agent:${CHILD}`);
    expect(mention).toHaveClass('mention', 'mention-agent');
    expect(mention.style.getPropertyValue('--mention')).toMatch(/^#/);
  });
});
