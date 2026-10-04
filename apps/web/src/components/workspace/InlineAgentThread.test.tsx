import type { ComponentProps } from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { AgentThreadSummary, RunActivityItem, RunView } from '../../api/client';
import { WithDirectory, MANAGER } from '../../test/fixtures';
import { jsonResponse, stubFetch } from '../../test/apiStub';
import { ChildEventLine, DelegationMessage } from './InlineAgentThread';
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
  it('đang chạy: "@A02 <brief>" rồi vòng quay "đang làm · <việc bằng lời thường>" · Xem luồng; bấm mở khung luồng', async () => {
    stubFetch((url) => (url.includes('/runs/run-1/activity') ? jsonResponse({ run_id: 'run-1', root_run_id: 'run-1', items: [
      step({ step_id: 'run-a:tool:1', kind: 'tool_call', tool_id: 'drive.search', activity_label: 'tìm sheet đội xe' }),
      step({ step_id: 'run-a:tool:2', kind: 'tool_call', status: 'running', tool_id: 'fleet.rows',
        activity_label: 'đọc bảng dữ liệu đội xe', started_at: at(2), finished_at: null }),
    ] }) : undefined));
    const onOpen = card(THREAD, { 'run-a': run({}) });
    const head = screen.getByTestId('task-head');
    expect(within(head).getByTestId('mention')).toHaveTextContent('@Phân tích mẫu');
    expect(head).toHaveTextContent('Tìm số xe có mặt sáng nay');
    // Mục E: việc đang làm bằng lời thường theo loại tool (không phải nhãn tool + args).
    await waitFor(() => expect(screen.getByTestId('task-status')).toHaveTextContent('đang làm · đọc dữ liệu'));
    expect(screen.getByTestId('task-status')).not.toHaveTextContent('fleet.rows');
    expect(screen.getByTestId('task-status').querySelector('.spin')).not.toBeNull();
    expect(screen.getByTestId('task-line')).toHaveTextContent('Xem luồng');
    fireEvent.click(screen.getByTestId('task-reply'));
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

  it('"@A02" là @nhắc theo màu avatar của agent, nền nhạt (phản hồi #11)', () => {
    stubFetch(() => undefined);
    card({ ...THREAD, status: 'done', with_state: 'done', with_ref: null }, {});
    const mention = within(screen.getByTestId('task-head')).getByTestId('mention');
    expect(mention).toHaveTextContent('@Phân tích mẫu');
    expect(mention).toHaveAttribute('data-mention', `agent:${CHILD}`);
    expect(mention).toHaveClass('mention', 'mention-agent');
    expect(mention.style.getPropertyValue('--mention')).toMatch(/^#/);
  });
});

describe('DelegationMessage — brief dài', () => {
  it('brief kẹp 2 dòng, "Xem thêm" mở đầy đủ; không có viền thẻ (hàng trả lời kiểu Slack)', () => {
    stubFetch(() => undefined);
    const long = `${'Đánh giá tình trạng xe ca sáng KV01 lúc 06:00 và 06:10. '.repeat(4)}Báo lại số xe sẵn sàng.`;
    render(<WithDirectory><DelegationMessage thread={{ ...THREAD, status: 'done', with_state: 'done' }} text={long} runs={{}}
      viewer={MANAGER} onOpen={vi.fn()} /></WithDirectory>);
    expect(screen.getByTestId('task-head')).toHaveClass('line-clamp-2');
    fireEvent.click(screen.getByRole('button', { name: 'Xem thêm' }));
    expect(screen.getByTestId('task-head')).not.toHaveClass('line-clamp-2');
    expect(screen.getByRole('button', { name: 'Thu gọn' })).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByTestId('task-line').querySelector('.task-card')).toBeNull();
    expect(screen.getByTestId('task-reply')).toHaveClass('thread-reply');
  });
});

describe('ChildEventLine (phòng vòng 2, mục F)', () => {
  const line = (event: ComponentProps<typeof ChildEventLine>['event']) => {
    const onOpen = vi.fn();
    const utils = render(<WithDirectory><ChildEventLine thread={THREAD} event={event} time={at(40)} onOpen={onOpen} /></WithDirectory>);
    return { ...utils, onOpen };
  };

  it('báo xong: "<con> → <cha> · Báo cáo xong: <câu đầu>" · HH:mm · Xem luồng (bấm mở luồng)', () => {
    const { onOpen } = line({ kind: 'reported', text: '**Có 112/136 xe sẵn sàng.** Chi tiết theo khu bên dưới.' });
    const event = screen.getByTestId('child-event');
    expect(event).toHaveTextContent('Phân tích mẫu → Điều phối mẫu · Báo cáo xong: Có 112/136 xe sẵn sàng.');
    expect(event).not.toHaveTextContent('Chi tiết theo khu');
    expect(event).toHaveTextContent(formatClock(at(40)));
    fireEvent.click(within(event).getByRole('button', { name: 'Xem luồng' }));
    expect(onOpen).toHaveBeenCalledWith(THREAD);
  });

  it('không làm xong / đã dừng / cần một người', () => {
    const { unmount } = line({ kind: 'failed', text: 'Thiếu quyền đọc bảng trạng thái.' });
    expect(screen.getByTestId('child-event')).toHaveTextContent('Không làm xong: Thiếu quyền đọc bảng trạng thái.');
    unmount();
    const stopped = line({ kind: 'stopped' });
    expect(screen.getByTestId('child-event')).toHaveTextContent('Phân tích mẫu → Điều phối mẫu · Đã dừng');
    stopped.unmount();
    line({ kind: 'asks', person: MANAGER, need: 'answer' });
    const asks = screen.getByTestId('child-event');
    expect(within(asks).getByTestId('mention')).toHaveAttribute('data-mention', `user:${MANAGER}`);
    expect(asks).toHaveTextContent('Cần câu trả lời');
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
