import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { AgentThreadSummary, RunActivityItem, RunView } from '../../api/client';
import { WithDirectory, MANAGER } from '../../test/fixtures';
import { jsonResponse, stubFetch } from '../../test/apiStub';
import { DelegationMessage } from './StepCards';
import { formatClock } from './MessageRow';
import { publishActivity } from './liveStatus';
import { MEMBER_HUES, memberTone } from './RoomParts';

/** Phòng vòng 2 (mục D/F): tin giao việc "@A02 <brief>" + hàng trả lời kiểu Slack; dòng sự kiện khi con xong. Dữ liệu tổng hợp. */
const ROOT = 'sample-orchestrator';
const CHILD = 'stock-analyst';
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

function card(thread: AgentThreadSummary, runs: Record<string, RunView>) {
  const onOpen = vi.fn();
  render(<WithDirectory><DelegationMessage thread={thread} runs={runs} viewer={MANAGER} onOpen={onOpen} /></WithDirectory>);
  return onOpen;
}

afterEach(() => vi.unstubAllGlobals());

describe('DelegationMessage (phòng vòng 2, mục D)', () => {
  it('Spec 062 (D5 sửa đổi 10/10): việc ngoài kế hoạch là một dòng, không thẻ — @agent + tên ngắn + "đang làm · …"', async () => {
    stubFetch((url) => (url.includes('/runs/run-1/activity') ? jsonResponse({ run_id: 'run-1', root_run_id: 'run-1', items: [
      step({ step_id: 'run-a:tool:1', kind: 'tool_call', tool_id: 'drive.search', activity_label: 'tìm sheet đội xe' }),
      step({ step_id: 'run-a:tool:2', kind: 'tool_call', status: 'running', tool_id: 'fleet.rows',
        activity_label: 'đọc bảng dữ liệu đội xe', started_at: at(2), finished_at: null }),
    ] }) : undefined));
    const onOpen = card(THREAD, { 'run-a': run({}) });
    // Thẻ bước chỉ đến từ tool `plan_update`: việc giao ngoài kế hoạch không có thẻ.
    expect(screen.queryByTestId('step-card')).toBeNull();
    expect(screen.getByTestId('task-head')).toHaveTextContent('@Phân tích mẫu');
    expect(screen.getByTestId('task-title')).toHaveTextContent('Tìm số xe có mặt sáng nay');
    const cardEl = screen.getByTestId('task-reply');
    expect(cardEl).toHaveTextContent('Xem luồng');
    // Mục E: việc đang làm bằng lời thường theo loại tool (không phải nhãn tool + args).
    await waitFor(() => expect(screen.getByTestId('task-status')).toHaveTextContent('đang làm · đọc dữ liệu'));
    expect(screen.getByTestId('task-status')).not.toHaveTextContent('fleet.rows');
    expect(screen.getByTestId('task-status').querySelector('.spin')).not.toBeNull();
    fireEvent.click(cardEl);
    expect(onOpen).toHaveBeenCalledWith(THREAD);
  });

  it('run con chờ provider: "API status: down" + giờ thử lại; không đọc dòng hoạt động', () => {
    const stub = stubFetch(() => undefined);
    card(THREAD, { 'run-a': run({ status: 'waiting_human', wait_reason: 'provider_backoff', wait_id: 'w', wait_revision: 1,
      resume_after: at(30) }) });
    expect(within(screen.getByTestId('task-status')).getByTestId('provider-down')).toHaveTextContent('API status: down');
    expect(stub.callsTo('/activity')).toHaveLength(0);
  });

  it('xong: "N bước · xong HH:mm" (số bước lấy từ dòng hoạt động dòng lượt đã đọc, không tự đọc lại)', () => {
    const stub = stubFetch(() => undefined);
    publishActivity(`${MANAGER}:run-1`, [step({ step_id: 'run-a:tool:1', kind: 'tool_call' }),
      step({ step_id: 'run-a:tool:2', kind: 'sandbox_exec' }), step({ step_id: 'run-1:tool:1', kind: 'tool_call', run_id: 'run-1' })]);
    card({ ...THREAD, status: 'done', with_state: 'done', with_ref: null, updated_at: at(42),
      result_preview: '**Có 112/136 xe.** Chi tiết theo khu.' }, {});
    expect(screen.getByTestId('task-status')).toHaveTextContent(`2 bước · xong ${formatClock(at(42))}`);
    expect(screen.getByTestId('task-status')).not.toHaveTextContent('✓');
    expect(stub.callsTo('/activity')).toHaveLength(0);
  });

  it('chờ người: đồng hồ tĩnh "Đang chờ bạn trả lời" (không vòng quay); dừng/lỗi: "✕ đã dừng" / "✕ lỗi"', () => {
    stubFetch(() => undefined);
    card({ ...THREAD, status: 'waiting_human', with_state: 'answer', with_ref: MANAGER },
      { 'run-a': run({ status: 'waiting_human', wait_reason: 'input', wait_id: 'w', wait_revision: 1 }) });
    const status = screen.getByTestId('task-status');
    expect(status).toHaveTextContent('Đang chờ bạn trả lời');
    expect(status.querySelector('.spin')).toBeNull();
    expect(status.querySelector('svg')).not.toBeNull();
  });

  it('dừng hoặc lỗi', () => {
    stubFetch(() => undefined);
    card({ ...THREAD, status: 'failed', with_state: 'stopped', with_ref: null }, {});
    expect(screen.getByTestId('task-status')).toHaveTextContent('✕đã dừng');
  });

  it('có trả lời trong luồng: "N trả lời" (không tính tin giao việc)', () => {
    stubFetch(() => undefined);
    card({ ...THREAD, status: 'done', with_state: 'done', with_ref: null, message_count: 3 }, {});
    expect(screen.getByTestId('task-replies')).toHaveTextContent('2 trả lời');
  });
});

describe('DelegationMessage — brief ẩn ở luồng chính (Spec 062 D1)', () => {
  it('brief dài: chỉ còn tên ngắn (câu đầu, ≤ 60 ký tự); phần còn lại chỉ ở khung luồng', () => {
    stubFetch(() => undefined);
    const long = `${'Đánh giá tình trạng xe ca sáng KV01 lúc 06:00 và 06:10 cho toàn bộ khu vực trung tâm. '.repeat(2)}Báo lại số xe sẵn sàng.`;
    render(<WithDirectory><DelegationMessage thread={{ ...THREAD, status: 'done', with_state: 'done' }} text={long} runs={{}}
      viewer={MANAGER} onOpen={vi.fn()} /></WithDirectory>);
    const title = screen.getByTestId('task-title').textContent ?? '';
    expect(title.length).toBeLessThanOrEqual(60);
    expect(title.startsWith('Đánh giá tình trạng xe ca sáng KV01')).toBe(true);
    expect(screen.getByTestId('task-line')).not.toHaveTextContent('Báo lại số xe sẵn sàng');
  });

  it('brief markdown: chỉ câu mục tiêu, không gạch đầu dòng hay danh sách', () => {
    stubFetch(() => undefined);
    const brief = '**Đánh giá tình trạng xe ca sáng KV01.**\n\n- Mốc 06:00 và 06:10 ngày 29/09\n- Trả số xe sẵn sàng';
    render(<WithDirectory><DelegationMessage thread={{ ...THREAD, status: 'done', with_state: 'done' }} text={brief} runs={{}}
      viewer={MANAGER} onOpen={vi.fn()} /></WithDirectory>);
    expect(screen.getByTestId('task-title')).toHaveTextContent('Đánh giá tình trạng xe ca sáng KV01');
    expect(screen.queryAllByRole('listitem')).toHaveLength(0);
    expect(screen.getByTestId('task-line')).not.toHaveTextContent('Mốc 06:00');
  });
});

describe('Màu người (phản hồi #7)', () => {
  it('không trùng màu agent: mọi sắc độ người cách ≥ 25° khỏi năm màu mascot (đỏ, vàng, xanh lá, xanh lam, tím)', () => {
    const agentHues = [357, 43, 140, 220, 266];
    const distance = (a: number, b: number) => Math.min(Math.abs(a - b), 360 - Math.abs(a - b));
    for (const hue of MEMBER_HUES) {
      expect(Math.min(...agentHues.map((agent) => distance(hue, agent)))).toBeGreaterThanOrEqual(25);
    }
    expect(memberTone(3)).toEqual(memberTone(11));
    expect(new Set(MEMBER_HUES).size).toBe(MEMBER_HUES.length);
  });
});
