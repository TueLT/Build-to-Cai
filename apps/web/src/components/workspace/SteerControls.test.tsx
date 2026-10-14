import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { Message, RequestView, RunView } from '../../api/client';
import { DEV_PERSONAS } from '../../api/identities';
import { WithDirectory, MANAGER } from '../../test/fixtures';
import { jsonResponse, stubFetch } from '../../test/apiStub';
import { ConversationView } from './ConversationView';
import { applyTarget, ownActiveRuns } from './steerTargets';

/** Spec 055 §4 (slice 2): Điều hướng, Dừng, hàng đợi theo requester, @agent, Áp dụng. Dữ liệu tổng hợp. */
const LEAD = 'sample-orchestrator';
const ANALYST = 'stock-analyst';
const OTHER = 'user-khac-tong-hop';

function run(overrides: Partial<RunView> = {}): RunView {
  return {
    run_id: 'run-1', status: 'running', wait_reason: null, wait_id: null, wait_revision: null, proposal_id: null,
    agent_ref: LEAD, child_refs: [], output_refs: [], version: 1, has_debate: false, ...overrides,
  } as RunView;
}

function message(overrides: Partial<Message> & Pick<Message, 'message_id'>): Message {
  return {
    conversation_id: 'conv-1', author_ref: MANAGER, text: 'Xin chao', created_at: '2026-10-04T00:00:00Z',
    sequence: 1, source_refs: [], request_id: 'req-1', run_id: null, ...overrides,
  } as Message;
}

const REQUEST = {
  request_id: 'req-1', conversation_id: 'conv-1', requester_id: MANAGER, status: 'active', target_agent_id: LEAD,
  enqueue_sequence: 1, version: 3, run_id: 'run-1',
} as RequestView;
const ROOT = run({ status: 'waiting_children', child_refs: ['run-2'] });
const CHILD = run({ run_id: 'run-2', agent_ref: ANALYST });
const TREE = { requests: [REQUEST], runs: { 'run-1': ROOT, 'run-2': CHILD }, history: [message({ message_id: 'msg-user' })] };
const AGENTS = [
  { agent_id: LEAD, name: 'Điều phối mẫu', description: '' },
  { agent_id: ANALYST, name: 'Phân tích mẫu', description: '' },
];

type Props = React.ComponentProps<typeof ConversationView>;

// "@" chỉ có trong phòng (chat riêng không nhắc agent): test nhắc agent dựng hội thoại phòng có LEAD và ANALYST.
const ROOM_VIEW = { conversation: { conversation_id: 'conv-1', target_agent_id: LEAD, created_at: '2026-10-04T00:00:00Z',
  title: null, version: 1, kind: 'room', room_id: 'phong-mau' } as Props['conversation'],
room: { room_id: 'phong-mau', name: 'Phòng mẫu', lead_agent_id: LEAD, agent_ids: [ANALYST], conversation_id: 'conv-1',
  members: [] } as unknown as Props['room'] };
const ROOM_COMPOSER = 'Nhắn #Phòng mẫu — gõ @ để giao việc cho agent';

function view(overrides: Partial<Props>) {
  const props: Props = {
    conversation: { conversation_id: 'conv-1', target_agent_id: LEAD, created_at: '2026-10-04T00:00:00Z', title: null, version: 1 },
    targetAgentId: LEAD, history: [], outbox: [], requests: [], runs: {},
    sending: false, replyPending: false, error: null, polling: false, pollExhausted: false,
    onResumePolling: vi.fn(), onSendMessage: vi.fn(), onOpenApproval: vi.fn(), onReply: vi.fn(),
    currentPersona: DEV_PERSONAS[MANAGER], agentOptions: AGENTS, ...overrides,
  };
  return render(<WithDirectory><ConversationView {...props} /></WithDirectory>);
}

const row = (runId: string) => screen.getAllByTestId('task-controls').find((item) => item.dataset.runId === runId)!;

describe('Spec 055 §4: Điều hướng và Dừng', () => {
  it('việc đang chạy của viewer có Điều hướng (khung soạn nhỏ) và Dừng (xác nhận) cho đúng run', () => {
    const onSteerRun = vi.fn();
    const onStopRun = vi.fn();
    view({ ...TREE, onSteerRun, onStopRun });
    // User bỏ 06/10: dòng lượt agent gốc không còn Điều hướng/Dừng (dừng bằng Tạm dừng ở khung soạn); danh sách cạnh
    // khung soạn chỉ còn việc không có chỗ nào khác (run con chưa có thẻ việc).
    const turn = screen.getByRole('region', { name: 'Hoạt động của Điều phối mẫu' });
    expect(within(turn).queryByTestId('task-controls')).toBeNull();
    const region = screen.getByRole('region', { name: 'Việc đang chạy của bạn' });
    expect(within(region).getAllByTestId('task-controls').map((item) => item.dataset.runId)).toEqual(['run-2']);

    fireEvent.click(within(row('run-2')).getByRole('button', { name: 'Điều hướng' }));
    const input = within(row('run-2')).getByRole('textbox');
    fireEvent.change(input, { target: { value: 'Đừng dùng sheet, xem bảng dữ liệu đội xe' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(onSteerRun).toHaveBeenCalledWith(REQUEST, CHILD, 'Đừng dùng sheet, xem bảng dữ liệu đội xe', undefined);
    expect(within(row('run-2')).queryByRole('textbox')).toBeNull();

    fireEvent.click(within(row('run-2')).getByRole('button', { name: 'Dừng' }));
    expect(onStopRun).not.toHaveBeenCalled();
    fireEvent.click(within(row('run-2')).getByRole('button', { name: 'Xác nhận dừng' }));
    expect(onStopRun).toHaveBeenCalledWith(CHILD);
  });

  it('việc agent giao: điều hướng/Dừng là khung soạn của khung luồng (wireframe 04/10); không còn danh sách cạnh khung soạn', async () => {
    const onSteerRun = vi.fn();
    const onStopRun = vi.fn();
    const thread = {
      thread_id: 'asg-1', conversation_id: 'conv-1', parent_thread_id: null, depth: 0, root_run_id: 'run-1',
      request_id: 'req-1', parent_run_id: 'run-1', child_run_id: 'run-2', from_agent_ref: LEAD, to_agent_ref: ANALYST,
      objective_preview: 'Doc so lieu kho', status: 'working', wait_reason: null, with_state: 'working', with_ref: ANALYST,
      result_preview: null, message_count: 0, created_at: '2026-10-04T00:00:01Z', updated_at: '2026-10-04T00:00:01Z',
      requester_ref: MANAGER, reference_assignment_ids: [],
    } as NonNullable<Props['threads']>[number];
    stubFetch((url) => (url.includes('/threads/asg-1') ? jsonResponse({ ...thread, objective: 'Doc so lieu kho', items: [] })
      : url.includes('/runs/run-2') && !url.includes('activity') ? jsonResponse(CHILD) : undefined));
    view({ ...TREE, threads: [thread], onSteerRun, onStopRun });
    expect(screen.queryByRole('region', { name: 'Việc đang chạy của bạn' })).toBeNull();
    // Thẻ việc không có nút; bấm thẻ mở khung luồng.
    const line = screen.getByTestId('task-line');
    expect(within(line).queryByRole('button', { name: 'Điều hướng' })).toBeNull();
    fireEvent.click(within(line).getByRole('button'));
    const composer = await screen.findByTestId('thread-composer');
    expect(composer).toHaveAttribute('data-mode', 'steer');
    const input = within(composer).getByRole('textbox', { name: 'Điều hướng Phân tích mẫu…' });
    fireEvent.change(input, { target: { value: 'Xem bảng dữ liệu đội xe' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(onSteerRun).toHaveBeenCalledWith(REQUEST, CHILD, 'Xem bảng dữ liệu đội xe', undefined);
    fireEvent.click(within(composer).getByRole('button', { name: 'Dừng' }));
    fireEvent.click(within(composer).getByRole('button', { name: 'Xác nhận dừng' }));
    expect(onStopRun).toHaveBeenCalledWith(CHILD);
  });

  it('Esc trong khung chỉ dẫn chỉ đóng khung, không tạm dừng cả yêu cầu', () => {
    const onPauseRequest = vi.fn();
    view({ ...TREE, onSteerRun: vi.fn(), onStopRun: vi.fn(), onPauseRequest });
    fireEvent.click(within(row('run-2')).getByRole('button', { name: 'Điều hướng' }));
    fireEvent.keyDown(within(row('run-2')).getByRole('textbox'), { key: 'Escape' });
    expect(within(row('run-2')).queryByRole('textbox')).toBeNull();
    expect(onPauseRequest).not.toHaveBeenCalled();
  });

  it('đã bấm Dừng: "Đang dừng…", không còn nút Điều hướng; việc của người khác không có nút', () => {
    const { rerender } = view({ ...TREE, runs: { 'run-1': ROOT, 'run-2': { ...CHILD, stop_requested: true } },
      onSteerRun: vi.fn(), onStopRun: vi.fn() });
    expect(within(row('run-2')).getByRole('status')).toHaveTextContent('Đang dừng…');
    expect(within(row('run-2')).queryByRole('button', { name: 'Điều hướng' })).toBeNull();
    rerender(<WithDirectory><ConversationView conversation={null} targetAgentId={LEAD}
      history={TREE.history} outbox={[]} requests={[{ ...REQUEST, requester_id: OTHER }]} runs={TREE.runs} sending={false}
      replyPending={false} error={null} polling={false} pollExhausted={false} onResumePolling={vi.fn()}
      onSendMessage={vi.fn()} onOpenApproval={vi.fn()} onReply={vi.fn()} currentPersona={DEV_PERSONAS[MANAGER]}
      onSteerRun={vi.fn()} onStopRun={vi.fn()} /></WithDirectory>);
    expect(screen.queryByRole('region', { name: 'Việc đang chạy của bạn' })).toBeNull();
  });

  it('tin chỉ dẫn hiện "Điều hướng việc của <agent>"', () => {
    view({ ...TREE, history: [...TREE.history, message({ message_id: 'msg:run-2:guidance:1', sequence: 2,
      text: 'Đừng dùng sheet', run_id: 'run-2', addressed_to: [`agent:${ANALYST}`] })] });
    expect(screen.getByText(/Điều hướng việc của/)).toBeInTheDocument();
  });
});

describe('Spec 055 §4: hàng đợi theo requester, @agent, Áp dụng', () => {
  it('tin của viewer sau việc của chính viewer đang chạy → "Chờ · bắt đầu sau việc hiện tại"', () => {
    const queued = { ...REQUEST, request_id: 'req-2', status: 'queued', run_id: null, enqueue_sequence: 2,
      queue: { position: 1, ahead_active: true, ahead_request_id: 'req-1', ahead_status: 'running', wait_reason: null,
        waiting_on_viewer: false, proposal_id: null, question_message_id: null } } as RequestView;
    view({ ...TREE, requests: [REQUEST, queued], history: [...TREE.history,
      message({ message_id: 'msg-2', request_id: 'req-2', sequence: 2, text: 'Tin sau' })] });
    expect(screen.getByTestId('queued-notice')).toHaveTextContent('Chờ · bắt đầu sau việc hiện tại');
  });

  it('phòng: gõ "@" chọn agent → tin gửi kèm mentions agent:<id>; xóa "@tên" thì không gửi kèm', () => {
    const onSendMessage = vi.fn();
    view({ ...ROOM_VIEW, onSendMessage });
    const composer = screen.getByRole('combobox', { name: ROOM_COMPOSER });
    fireEvent.change(composer, { target: { value: '@Phân' } });
    const list = screen.getByRole('listbox', { name: 'Nhắc agent' });
    fireEvent.mouseDown(within(list).getByRole('option', { name: /Phân tích mẫu/ }));
    expect(composer).toHaveValue('@Phân tích mẫu ');
    fireEvent.change(composer, { target: { value: '@Phân tích mẫu tìm số xe có mặt sáng nay' } });
    fireEvent.click(screen.getByRole('button', { name: 'Gửi' }));
    expect(onSendMessage).toHaveBeenCalledWith('@Phân tích mẫu tìm số xe có mặt sáng nay', [`agent:${ANALYST}`]);

    fireEvent.change(composer, { target: { value: '@Phân' } });
    fireEvent.mouseDown(within(screen.getByRole('listbox', { name: 'Nhắc agent' })).getByRole('option', { name: /Phân tích mẫu/ }));
    fireEvent.change(composer, { target: { value: 'tin thường' } });
    fireEvent.click(screen.getByRole('button', { name: 'Gửi' }));
    expect(onSendMessage).toHaveBeenLastCalledWith('tin thường');
  });

  it('phòng: dán "@<tên agent>" không qua danh sách vẫn gửi kèm mentions; tên dài nhất thắng, "@" dính chữ thì không tính', () => {
    const onSendMessage = vi.fn();
    const PRO = 'stock-analyst-pro';
    view({ ...ROOM_VIEW, room: { ...ROOM_VIEW.room!, agent_ids: [ANALYST, PRO] }, onSendMessage,
      agentOptions: [...AGENTS, { agent_id: PRO, name: 'Phân tích mẫu nâng cao', description: '' }] });
    const composer = screen.getByRole('combobox', { name: ROOM_COMPOSER });
    const send = (text: string) => {
      fireEvent.change(composer, { target: { value: text } });
      fireEvent.click(screen.getByRole('button', { name: 'Gửi' }));
    };

    send('@Phân tích mẫu sáng nay nhiều xe nằm, xem cho tôi');
    expect(onSendMessage).toHaveBeenLastCalledWith('@Phân tích mẫu sáng nay nhiều xe nằm, xem cho tôi', [`agent:${ANALYST}`]);
    send('@Phân tích mẫu nâng cao xem kho');
    expect(onSendMessage).toHaveBeenLastCalledWith('@Phân tích mẫu nâng cao xem kho', [`agent:${PRO}`]);
    send('@Điều phối mẫu, @Phân tích mẫu: chia việc');
    expect(onSendMessage).toHaveBeenLastCalledWith('@Điều phối mẫu, @Phân tích mẫu: chia việc', [`agent:${LEAD}`, `agent:${ANALYST}`]);
    send('gửi a@Phân tích mẫu hoặc @Phân tích mẫux');
    expect(onSendMessage).toHaveBeenLastCalledWith('gửi a@Phân tích mẫu hoặc @Phân tích mẫux');
  });

  it('tin của người khác nhắc agent đang làm việc cho viewer → Áp dụng gửi chỉ dẫn kèm tin gốc', () => {
    const onSteerRun = vi.fn();
    const foreign = message({ message_id: 'msg-other', author_ref: OTHER, request_id: null, sequence: 2,
      text: 'Xem bảng dữ liệu đội xe thay vì sheet', addressed_to: [`agent:${ANALYST}`] });
    const { unmount } = view({ ...TREE, history: [...TREE.history, foreign], onSteerRun, onStopRun: vi.fn() });
    fireEvent.click(screen.getByRole('button', { name: 'Áp dụng' }));
    expect(onSteerRun).toHaveBeenCalledWith(REQUEST, CHILD, 'Xem bảng dữ liệu đội xe thay vì sheet', 'msg-other');
    unmount();

    // Đã áp dụng (chỉ dẫn mang tin gốc) → không còn nút.
    const applied = message({ message_id: 'msg:run-2:guidance:1', sequence: 3, text: foreign.text, run_id: 'run-2',
      addressed_to: [`agent:${ANALYST}`], source_message_id: 'msg-other' });
    view({ ...TREE, history: [...TREE.history, foreign, applied], onSteerRun, onStopRun: vi.fn() });
    expect(screen.queryByRole('button', { name: 'Áp dụng' })).toBeNull();
  });
});

describe('steerTargets', () => {
  it('chỉ run chưa kết thúc của request active do viewer gửi; Áp dụng chọn việc sâu nhất của agent được nhắc', () => {
    const done = run({ run_id: 'run-3', agent_ref: ANALYST, status: 'succeeded' });
    const runs = { 'run-1': { ...ROOT, child_refs: ['run-2', 'run-3'] }, 'run-2': CHILD, 'run-3': done };
    expect(ownActiveRuns([REQUEST], runs, MANAGER).map((item) => [item.run.run_id, item.depth])).toEqual([
      ['run-1', 0], ['run-2', 1]]);
    expect(ownActiveRuns([REQUEST], runs, OTHER)).toEqual([]);
    const foreign = message({ message_id: 'm', author_ref: OTHER, addressed_to: [`agent:${ANALYST}`] });
    expect(applyTarget(foreign, [], [REQUEST], runs, MANAGER, new Set([LEAD, ANALYST]))?.run.run_id).toBe('run-2');
    // Tin của agent hoặc của chính viewer không có Áp dụng.
    expect(applyTarget({ ...foreign, author_ref: LEAD }, [], [REQUEST], runs, MANAGER, new Set([LEAD]))).toBeUndefined();
    expect(applyTarget({ ...foreign, author_ref: MANAGER }, [], [REQUEST], runs, MANAGER, new Set())).toBeUndefined();
  });
});
