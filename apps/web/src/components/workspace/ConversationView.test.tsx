import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import { ApiError, type EffectStatus, type Message, type RequestView, type RunView } from '../../api/client';
import { DEV_PERSONAS } from '../../api/identities';
import { AGENTS, WithDirectory, MANAGER, directoryValue, task } from '../../test/fixtures';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';
import { formatPausedSince } from './pausedSince';
import { changeLanguage } from '../../i18n';
import { ConversationView } from './ConversationView';
import { setChatLayout } from '../../lib/chatLayout';
import { setChatStyle } from '../../lib/chatStyle';
import { formatClock } from './MessageRow';
import { memberTone } from './RoomParts';
import { PinnedAgentsContext, usePinnedAgentsState } from '../../api/usePinnedAgents';
import {
  WorkspaceStreamContext, type AnswerDelta, type AnswerDeltaListener, type WorkspaceStream,
} from '../../api/useWorkspaceStream';

/** Dữ liệu tổng hợp cho test hiển thị hội thoại; không phải dữ liệu thật. */
const AGENT = 'sample-orchestrator';
const REPLY_TEXT = 'Ket qua tong hop cho kho mau: so lieu da doc xong, khong co bat thuong nao can xu ly them.';

/** Phiếu duyệt ghi sheet (effect tool) có bản xem trước, người duyệt là viewer. */
const APPROVAL_VIEW = {
  proposal_id: 'prop-1', run_id: 'run-1', revision: 2, version: 5, status: 'pending', kind: 'effect',
  action: 'tool.write', approver_ref: MANAGER, recipient_ref: AGENT, candidates: [], content_digest: 'digest',
  expires_at: '2099-01-01T00:00:00Z', source_refs: [], effect_ref: null, step: null,
  canonical_payload: { title: 'Cập nhật giá 12 SKU', summary: 'Giảm trung bình 6% cho nhóm Gia dụng.', fields: { range: 'F2:F6' } },
  tool_effect: {
    connector: 'mcp', connector_id: 'gsheets', input_schema: {}, remote_tool: 'update_cells', risk_tier: 'W',
    tool_id: 'sheets.update_cells',
    preview: { status: 'ok', name: 'Giá bán', target: 'Sheet1!F2:F6', changes_total: 5, changes_truncated: false,
      changes: [2, 3, 4, 5, 6].map((row) => ({ cell: `F${row}`, before: `${row}00000`, after: `${row}50000` })) },
  },
};

function message(overrides: Partial<Message> & Pick<Message, 'message_id'>): Message {
  return {
    conversation_id: 'conv-1', author_ref: MANAGER, text: 'Xin chao', created_at: '2026-09-25T00:00:00Z',
    sequence: 1, source_refs: [], request_id: 'req-1', run_id: null, ...overrides,
  } as Message;
}

const USER_MESSAGE = message({ message_id: 'msg-user' });
const AGENT_MESSAGE = message({ message_id: 'msg-agent', author_ref: AGENT, text: REPLY_TEXT, sequence: 2, run_id: null });

function run(overrides: Partial<RunView> = {}): RunView {
  return {
    run_id: 'run-1', status: 'running', wait_reason: null, wait_id: null, wait_revision: null, proposal_id: null,
    agent_ref: AGENT, child_refs: [], output_refs: [], version: 1, has_debate: false, ...overrides,
  } as RunView;
}

const REQUEST = {
  request_id: 'req-1', conversation_id: 'conv-1', requester_id: MANAGER, status: 'active', target_agent_id: AGENT,
  enqueue_sequence: 1, version: 1, run_id: 'run-1',
} as RequestView;

type Props = React.ComponentProps<typeof ConversationView>;

function props(overrides: Partial<Props> = {}): Props {
  return {
    conversation: { conversation_id: 'conv-1', target_agent_id: AGENT, created_at: '2026-09-25T00:00:00Z', title: null, version: 1 },
    targetAgentId: AGENT, history: [], outbox: [], requests: [], runs: {},
    sending: false, replyPending: false, error: null, polling: false, pollExhausted: false,
    onResumePolling: vi.fn(), onSendMessage: vi.fn(), onOpenApproval: vi.fn(), onReply: vi.fn(),
    currentPersona: DEV_PERSONAS[MANAGER], ...overrides,
  };
}

function view(initial: Partial<Props>) {
  const utils = render(<WithDirectory><ConversationView {...props(initial)} /></WithDirectory>);
  const update = (next: Partial<Props>) =>
    utils.rerender(<WithDirectory><ConversationView {...props(next)} /></WithDirectory>);
  return { ...utils, update };
}

/** Chữ đang hiện trong tin nhắn của agent (văn bản markdown trải rộng, không bong bóng). */
function agentText(): string {
  const article = screen.getAllByRole('article', { name: 'Tin nhắn từ Điều phối mẫu' })[0];
  return article?.querySelector('.markdown')?.textContent ?? '';
}

afterEach(() => vi.useRealTimers());

/** SSE giả: giữ listener delta mà ConversationView đăng ký qua context. */
function fakeStream() {
  const listeners = new Set<AnswerDeltaListener>();
  // Phần tạm gom delta theo khung hình (useAnswerDrafts): `push` chạy luôn các khung hình đang chờ.
  const frames: FrameRequestCallback[] = [];
  vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => frames.push(callback));
  vi.stubGlobal('cancelAnimationFrame', () => {});
  const runFrames = () => { for (const callback of frames.splice(0)) callback(performance.now()); };
  const value: WorkspaceStream = {
    revision: 0, status: 'live', retry: vi.fn(),
    subscribeAnswerDeltas: (listener) => { listeners.add(listener); return () => { listeners.delete(listener); }; },
    subscribeReasoningDeltas: () => () => {}, subscribeActivity: () => () => {}, subscribeTyping: () => () => {},
    subscribePlanDrafting: () => () => {}, subscribeNotifications: () => () => {},
  };
  type Delta = Partial<AnswerDelta> & Pick<AnswerDelta, 'seq' | 'delta'>;
  const emit = (delta: Delta) => {
    for (const listener of listeners) listener({ kind: 'delta', delta: {
      conversation_id: 'conv-1', run_id: 'run-1', stream_id: 'stream-1', done: false, final: null, ...delta,
    } });
  };
  const push = (delta: Delta) => act(() => { emit(delta); runFrames(); });
  /** Các delta tới trong cùng một khung hình (chưa vẽ). */
  const pushInFrame = (...deltas: Delta[]) => act(() => { deltas.forEach(emit); });
  const nextFrame = () => act(() => { runFrames(); });
  const reset = () => act(() => { for (const listener of listeners) listener({ kind: 'reset' }); });
  return { value, push, pushInFrame, nextFrame, frames, reset };
}

function streamingView(initial: Partial<Props>) {
  const stream = fakeStream();
  const tree = (next: Partial<Props>) => (
    <WorkspaceStreamContext.Provider value={stream.value}>
      <WithDirectory><ConversationView {...props(next)} /></WithDirectory>
    </WorkspaceStreamContext.Provider>
  );
  const utils = render(tree(initial));
  return { ...utils, ...stream, update: (next: Partial<Props>) => utils.rerender(tree(next)) };
}

const draft = () => screen.queryByTestId('answer-draft');
const RUNNING = { history: [USER_MESSAGE], requests: [REQUEST], runs: { 'run-1': run() } };
const FINAL_MESSAGE = { ...AGENT_MESSAGE, run_id: 'run-1' };

describe('ConversationView — không còn chạy chữ giả', () => {
  it('tin nhắn agent mới hiện đủ chữ ngay, không cần timer', () => {
    vi.useFakeTimers();
    const { update } = view({ history: [USER_MESSAGE] });
    update({ history: [USER_MESSAGE, AGENT_MESSAGE] });
    expect(agentText()).toBe(REPLY_TEXT);
  });
});

describe('ConversationView — stream câu trả lời thật (Spec 021)', () => {
  it('delta hiện dần kèm con trỏ, rồi tin nhắn thật thay phần tạm', () => {
    const { push, update } = streamingView(RUNNING);
    push({ seq: 0, delta: 'Ket qua ' });
    expect(draft()).toHaveTextContent('Ket qua');
    expect(screen.getByTestId('answer-cursor')).toBeInTheDocument();
    push({ seq: 1, delta: 'tong hop' });
    expect(draft()?.textContent).toBe('Ket qua tong hop');
    const streaming = screen.getByRole('article', { name: /^Câu trả lời đang viết từ / });
    expect(streaming).toHaveAttribute('aria-busy', 'true');
    push({ seq: 2, delta: '', done: true, final: true });
    expect(draft()?.textContent).toBe('Ket qua tong hop');

    update({ ...RUNNING, history: [USER_MESSAGE, FINAL_MESSAGE], runs: { 'run-1': run({ status: 'succeeded', version: 2 }) } });
    expect(draft()).toBeNull();
    expect(agentText()).toBe(REPLY_TEXT);
  });

  it('F1 12/10: tin thật về trước khi delta được áp/tới (khung hình trễ, tab bị che): chỉ một câu trả lời; request sau không hiện lại phần tạm', () => {
    const final = message({ message_id: 'msg:run-1:final', kind: 'result', author_ref: AGENT, text: REPLY_TEXT,
      sequence: 2, run_id: 'run-1' } as Partial<Message> & Pick<Message, 'message_id'>);
    const done = { ...RUNNING, history: [USER_MESSAGE, final], requests: [{ ...REQUEST, status: 'completed' } as RequestView],
      runs: { 'run-1': run({ status: 'succeeded', version: 2 }) } };
    const { pushInFrame, nextFrame, push, update } = streamingView(RUNNING);
    // Delta tới khi run đang chạy, nhưng khung hình chưa chạy thì tin thật đã về.
    pushInFrame({ seq: 0, delta: 'Ket qua ' }, { seq: 1, delta: 'tong hop' });
    update(done);
    nextFrame();
    expect(draft()).toBeNull();
    // Phần cuối của stream tới sau tin thật (kênh delta trễ hơn outbox): vẫn không hiện.
    push({ seq: 2, delta: '', done: true, final: true });
    push({ stream_id: 'stream-late', seq: 0, delta: 'Ket qua tong hop', done: true, final: true });
    expect(draft()).toBeNull();
    expect(screen.getAllByRole('article', { name: 'Tin nhắn từ Điều phối mẫu' })).toHaveLength(1);
    // Request kế tiếp bắt đầu: phần tạm cũ không quay lại dưới tin mới.
    const next = message({ message_id: 'msg-user-2', sequence: 3, request_id: 'req-2', text: 'Cau hoi tiep' });
    update({ history: [USER_MESSAGE, final, next],
      requests: [...done.requests, { ...REQUEST, request_id: 'req-2', run_id: 'run-2', enqueue_sequence: 2 } as RequestView],
      runs: { ...done.runs, 'run-2': run({ run_id: 'run-2' }) } });
    push({ run_id: 'run-2', stream_id: 'stream-2', seq: 0, delta: 'Moi' });
    expect(screen.getAllByTestId('answer-draft')).toHaveLength(1);
    expect(draft()?.textContent).toBe('Moi');
  });

  it('07/10: delta tới trong cùng khung hình được gom, cập nhật luồng một lần ở khung hình kế tiếp', () => {
    const { pushInFrame, nextFrame, frames } = streamingView(RUNNING);
    // Khung hình đầu sau khi gắn (mép cuộn đo ở khung hình, không đo lúc gắn): chạy trước để chỉ còn khung hình của delta.
    nextFrame();
    pushInFrame({ seq: 0, delta: 'Ket ' }, { seq: 1, delta: 'qua ' }, { seq: 2, delta: 'tong hop' });
    // Chưa tới khung hình: chưa vẽ lại, chỉ hẹn đúng một khung hình cho cả ba delta.
    expect(draft()).toBeNull();
    expect(frames).toHaveLength(1);
    nextFrame();
    expect(draft()?.textContent).toBe('Ket qua tong hop');
  });

  it('outcome không phải final (done, final=false): bỏ phần tạm', () => {
    const { push } = streamingView(RUNNING);
    push({ seq: 0, delta: 'chu tam' });
    push({ seq: 1, delta: '', done: true, final: false });
    expect(draft()).toBeNull();
  });

  it('run dừng không có tin nhắn (output không hợp lệ/bị evidence rule chặn): bỏ phần tạm, hiện kết quả thật', () => {
    const { push, update } = streamingView(RUNNING);
    push({ seq: 0, delta: 'chu tam' });
    push({ seq: 1, delta: '', done: true, final: true });
    update({ ...RUNNING, runs: { 'run-1': run({ status: 'failed', version: 2 }) } });
    expect(draft()).toBeNull();
  });

  it('lượt sửa mở stream mới: thay phần tạm cũ', () => {
    const { push } = streamingView(RUNNING);
    push({ seq: 0, delta: 'ban dau' });
    push({ seq: 1, delta: '', done: true, final: true });
    push({ stream_id: 'stream-2', seq: 0, delta: 'ban sua' });
    expect(draft()?.textContent).toBe('ban sua');
  });

  it('hụt seq, vào giữa stream, mất kết nối hoặc conversation khác: không hiện phần tạm', () => {
    const { push, reset } = streamingView(RUNNING);
    push({ seq: 1, delta: 'giua chung' });
    expect(draft()).toBeNull();
    push({ stream_id: 'stream-2', seq: 0, delta: 'a' });
    push({ stream_id: 'stream-2', seq: 2, delta: 'c' });
    expect(draft()).toBeNull();
    push({ stream_id: 'stream-3', seq: 0, delta: 'moi' });
    expect(draft()).not.toBeNull();
    reset();
    expect(draft()).toBeNull();
    push({ conversation_id: 'conv-khac', stream_id: 'stream-4', seq: 0, delta: 'khac' });
    expect(draft()).toBeNull();
  });

  it('không có SSE (polling fallback): không có phần tạm, tin nhắn hoàn chỉnh hiện đủ', () => {
    const { update } = view(RUNNING);
    expect(draft()).toBeNull();
    update({ ...RUNNING, history: [USER_MESSAGE, FINAL_MESSAGE], runs: { 'run-1': run({ status: 'succeeded', version: 2 }) } });
    expect(agentText()).toBe(REPLY_TEXT);
  });
});

describe('ConversationView — trả lời agent đang chờ (Spec 030 B3)', () => {
  it('run waiting_human/input của chính viewer: khung soạn đổi nhãn, gửi reply cho đúng run, không gửi tin nhắn mới', () => {
    const waiting = run({ status: 'waiting_human', wait_reason: 'input', wait_id: 'run-1:input:1', wait_revision: 1 });
    const onReply = vi.fn();
    const onSendMessage = vi.fn();
    view({ history: [USER_MESSAGE], requests: [REQUEST], runs: { 'run-1': waiting }, onReply, onSendMessage });

    fireEvent.change(screen.getByRole('combobox', { name: 'Trả lời câu hỏi của agent' }), { target: { value: 'kho-a' } });
    fireEvent.click(screen.getByRole('button', { name: 'Trả lời agent' }));
    expect(onReply).toHaveBeenCalledWith(waiting, 'kho-a');
    expect(onSendMessage).not.toHaveBeenCalled();
  });

  it('chờ quyền: người có trang Quản trị thấy "Mở Role & quyền" thay cho gửi ticket; người khác thấy gửi ticket', () => {
    const waiting = run({ status: 'waiting_human', wait_reason: 'access', wait_id: 'run-1:access:1', wait_revision: 1 });
    const onOpenAccessSettings = vi.fn();
    const onRequestAccessTicket = vi.fn();
    const { update } = view({ history: [USER_MESSAGE], requests: [REQUEST], runs: { 'run-1': waiting },
      onOpenAccessSettings, onRequestAccessTicket });
    const banner = screen.getByTestId('reply-to');
    expect(banner).toHaveTextContent('Đang chờ cấp quyền');
    fireEvent.click(within(banner).getByRole('button', { name: 'Mở Role & quyền' }));
    expect(onOpenAccessSettings).toHaveBeenCalled();
    expect(within(banner).queryByRole('button', { name: 'Gửi ticket xin quyền' })).toBeNull();

    update({ history: [USER_MESSAGE], requests: [REQUEST], runs: { 'run-1': waiting }, onRequestAccessTicket });
    fireEvent.click(within(screen.getByTestId('reply-to')).getByRole('button', { name: 'Gửi ticket xin quyền' }));
    expect(onRequestAccessTicket).toHaveBeenCalledWith(expect.objectContaining({ type: 'access' }));
  });

  it('Spec 094: câu trả lời agent thiếu tool có nút "Đề xuất cho admin" mở ticket new_capability điền sẵn', () => {
    const answer = message({ message_id: 'msg:run-1:final', kind: 'result', author_ref: AGENT, sequence: 2, run_id: 'run-1',
      text: 'Chưa đọc được thư mục Drive vì agent chưa có tool đó.',
      report: { observations: [], hypotheses: [], limitations: ['Agent chưa có: đọc thư mục Drive'],
        missing_capability: 'đọc thư mục Drive' } });
    const done = { history: [USER_MESSAGE, answer], requests: [{ ...REQUEST, status: 'completed' } as RequestView],
      runs: { 'run-1': run({ status: 'succeeded' }) } };
    const onRequestAccessTicket = vi.fn();
    const { update } = view({ ...done, onRequestAccessTicket });
    expect(screen.queryByTestId('reply-to')).toBeNull();  // không còn chờ quyền
    fireEvent.click(screen.getByRole('button', { name: 'Đề xuất cho admin' }));
    expect(onRequestAccessTicket).toHaveBeenCalledWith({
      type: 'new_capability', title: 'Bổ sung cho Điều phối mẫu: đọc thư mục Drive',
      description: expect.stringContaining('Chưa đọc được thư mục Drive vì agent chưa có tool đó.\n\nCuộc trò chuyện: '),
    });
    // Người không gửi được ticket: không có nút; câu trả lời thường cũng không có.
    update({ ...done, onRequestAccessTicket: undefined });
    expect(screen.queryByRole('button', { name: 'Đề xuất cho admin' })).toBeNull();
    update({ ...done, history: [USER_MESSAGE, { ...answer, report: null }], onRequestAccessTicket });
    expect(screen.queryByRole('button', { name: 'Đề xuất cho admin' })).toBeNull();
  });

  it('run chờ câu trả lời của người khác, hoặc chờ duyệt: tin gửi đi vẫn là tin nhắn mới (xếp hàng)', () => {
    const onReply = vi.fn();
    const onSendMessage = vi.fn();
    const asked = run({ status: 'waiting_human', wait_reason: 'input', wait_id: 'run-1:input:1', wait_revision: 1 });
    const { update } = view({ history: [USER_MESSAGE], requests: [{ ...REQUEST, requester_id: 'user-khac' }],
      runs: { 'run-1': asked }, onReply, onSendMessage });
    fireEvent.change(screen.getByRole('combobox', { name: 'Nhập yêu cầu gửi cho agent…' }), { target: { value: 'tin moi' } });
    fireEvent.click(screen.getByRole('button', { name: 'Gửi' }));
    expect(onSendMessage).toHaveBeenLastCalledWith('tin moi');

    const approval = run({ status: 'waiting_human', wait_reason: 'approval', wait_id: 'prop-1', wait_revision: 1,
      proposal_id: 'prop-1' });
    update({ history: [USER_MESSAGE], requests: [REQUEST], runs: { 'run-1': approval }, onReply, onSendMessage });
    fireEvent.change(screen.getByRole('combobox', { name: 'Nhập yêu cầu gửi cho agent…' }), { target: { value: 'tin khac' } });
    fireEvent.click(screen.getByRole('button', { name: 'Gửi' }));
    expect(onSendMessage).toHaveBeenLastCalledWith('tin khac');
    expect(onReply).not.toHaveBeenCalled();
  });
});

describe('ConversationView — hàng chờ và hủy request đang chờ (Spec 029, Spec 030 B1)', () => {
  const approval = run({ status: 'waiting_human', wait_reason: 'approval', wait_id: 'prop-1', wait_revision: 1,
    proposal_id: 'prop-1' });
  const QUEUED_MESSAGE = message({ message_id: 'msg-queued', text: 'Cau hoi tiep theo', sequence: 3, request_id: 'req-2' });
  const queued = (queue: RequestView['queue']) => ({
    request_id: 'req-2', conversation_id: 'conv-1', requester_id: MANAGER, status: 'queued', target_agent_id: AGENT,
    enqueue_sequence: 2, version: 0, run_id: null, queue,
  } as RequestView);

  it('tin đang xếp hàng sau request chờ duyệt: hiện lý do và link mở thẳng màn duyệt đầy đủ của đúng phiếu', () => {
    const onOpenApproval = vi.fn();
    view({ history: [USER_MESSAGE, QUEUED_MESSAGE], runs: { 'run-1': approval }, onOpenApproval, requests: [REQUEST,
      queued({ position: 1, ahead_active: true, ahead_request_id: 'req-1', ahead_status: 'waiting_human',
        wait_reason: 'approval', waiting_on_viewer: true, proposal_id: 'prop-1' })] });
    expect(screen.getByText('Đang xếp hàng sau yêu cầu trước — đang chờ bạn duyệt')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Mở yêu cầu duyệt đang chờ' }));
    expect(onOpenApproval).toHaveBeenCalledWith('prop-1');
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('không có quyền xem request phía trước: chỉ "đang xếp hàng", không link; câu hỏi đang chờ có link cuộn', () => {
    const { update } = view({ history: [USER_MESSAGE, QUEUED_MESSAGE], runs: { 'run-1': approval },
      requests: [REQUEST, queued({ position: 1, ahead_active: true })] });
    expect(screen.getByText('Đang xếp hàng sau yêu cầu trước')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Mở yêu cầu duyệt đang chờ' })).toBeNull();
    // Không có request active phía trước (worker sắp nhận): không hiện dòng hàng chờ.
    update({ history: [USER_MESSAGE, QUEUED_MESSAGE], runs: { 'run-1': approval },
      requests: [queued({ position: 1, ahead_active: false })] });
    expect(screen.queryByText(/Đang xếp hàng/)).toBeNull();

    const question = message({ message_id: 'msg:run-1:wait:w1:1', author_ref: AGENT, text: 'Kho nao?', sequence: 2,
      run_id: 'run-1', request_id: null });
    update({ history: [USER_MESSAGE, question, QUEUED_MESSAGE], runs: { 'run-1': run() }, requests: [REQUEST,
      queued({ position: 2, ahead_active: true, ahead_request_id: 'req-1', ahead_status: 'waiting_human',
        wait_reason: 'input', waiting_on_viewer: true, question_message_id: 'msg:run-1:wait:w1:1' })] });
    expect(screen.getByText('Đang xếp hàng (thứ 2) sau yêu cầu trước — đang chờ bạn trả lời')).toBeInTheDocument();
    const target = document.getElementById('message-msg:run-1:wait:w1:1')!;
    target.scrollIntoView = vi.fn();
    fireEvent.click(screen.getByRole('button', { name: 'Xem câu hỏi đang chờ' }));
    expect(target.scrollIntoView).toHaveBeenCalled();
  });

  it('requester thấy nút hủy khi request đang chờ người; xác nhận thì gọi onCancelWaiting, đang chạy thì không có nút', () => {
    const onCancelWaiting = vi.fn();
    const { update } = view({ history: [USER_MESSAGE], requests: [REQUEST], runs: { 'run-1': approval }, onCancelWaiting });
    fireEvent.click(screen.getByRole('button', { name: 'Hủy yêu cầu đang chờ' }));
    fireEvent.click(screen.getByRole('button', { name: 'Xác nhận hủy' }));
    expect(onCancelWaiting).toHaveBeenCalledWith(REQUEST);

    update({ history: [USER_MESSAGE], requests: [REQUEST], runs: { 'run-1': run() }, onCancelWaiting });
    expect(screen.queryByRole('button', { name: 'Hủy yêu cầu đang chờ' })).toBeNull();
    update({ history: [USER_MESSAGE], requests: [{ ...REQUEST, requester_id: 'user-khac' }], runs: { 'run-1': approval },
      onCancelWaiting });
    expect(screen.queryByRole('button', { name: 'Hủy yêu cầu đang chờ' })).toBeNull();
  });
});

describe('ConversationView — hàng tin kiểu Slack (wireframe 04/10)', () => {
  it('bố cục hai phía: tin người khác/agent căn trái: avatar · tên · AGENT · giờ; tin của chính mình căn phải kiểu Teams (không avatar, tên chỉ cho trình đọc màn hình); tooltip tên là mô tả, không phải id', () => {
    setChatLayout('split');
    onTestFinished(() => setChatLayout('stream'));
    view({ history: [USER_MESSAGE, AGENT_MESSAGE] });
    expect(screen.getByRole('log', { name: 'Nội dung cuộc trò chuyện' })).toBeInTheDocument();
    const agent = screen.getByRole('article', { name: 'Tin nhắn từ Điều phối mẫu' });
    const author = within(agent).getByTestId('message-author');
    expect(author).toHaveTextContent('Điều phối mẫu');
    expect(author).toHaveAttribute('title', 'Điều phối');
    expect(within(agent).getByTestId('agent-badge')).toHaveTextContent('AGENT');
    expect(agent.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');
    expect(within(agent).getByTestId('message-head').querySelector('time'))
      .toHaveTextContent(formatClock(AGENT_MESSAGE.created_at));
    const own = screen.getByRole('article', { name: 'Tin nhắn từ Trưởng vận hành kho' });
    expect(within(own).getByTestId('message-author')).toHaveTextContent('Trưởng vận hành kho');
    expect(within(own).getByTestId('message-author')).toHaveAttribute('title', 'Vị trí mẫu');
    expect(within(own).queryByTestId('agent-badge')).toBeNull();
    expect(own).toHaveClass('msg-own');
    expect(within(own).getByTestId('message-author')).toHaveClass('sr-only');
    expect(within(own).queryByTestId('person-avatar')).toBeNull();
    expect(within(own).getByTestId('message-text').parentElement).toHaveClass('msg-bubble', 'own');
    // Vạch ngày trước tin đầu tiên.
    expect(screen.getAllByTestId('day-divider')).toHaveLength(1);
  });

  it('bố cục Slack (mặc định, cột giữa): tin của mình cũng căn trái, có avatar và tên như mọi người', () => {
    const { container } = view({ history: [USER_MESSAGE, AGENT_MESSAGE] });
    expect(container.querySelector('[data-chat-layout="stream"]')).not.toHaveClass('chat-wide');
    const own = screen.getByRole('article', { name: 'Tin nhắn từ Trưởng vận hành kho' });
    expect(own).not.toHaveClass('msg-own');
    expect(within(own).getByTestId('message-author')).toHaveTextContent('Trưởng vận hành kho');
    expect(within(own).getByTestId('message-author')).not.toHaveClass('sr-only');
    expect(within(own).getByTestId('person-avatar')).toBeInTheDocument();
    // Tin của người khác giữ nguyên.
    const agent = screen.getByRole('article', { name: 'Tin nhắn từ Điều phối mẫu' });
    expect(agent).not.toHaveClass('msg-own');
    expect(within(agent).getByTestId('agent-badge')).toBeInTheDocument();
  });

  it('Style hội thoại (Spec 099): mặc định Style 1 (minimal), chọn Style 2 thì gốc hội thoại có data-chat-style="bubble"', () => {
    const first = view({ history: [USER_MESSAGE, AGENT_MESSAGE] });
    expect(first.container.querySelector('[data-chat-layout]')).toHaveAttribute('data-chat-style', 'minimal');
    first.unmount();
    setChatStyle('bubble');
    onTestFinished(() => setChatStyle('minimal'));
    const { container } = view({ history: [USER_MESSAGE, AGENT_MESSAGE] });
    expect(container.querySelector('[data-chat-layout]')).toHaveAttribute('data-chat-style', 'bubble');
  });

  it('bố cục Slack sát trái: luồng tin bỏ cột giữa (class chat-wide), tin của mình vẫn căn trái; màn trống vẫn ở giữa', () => {
    setChatLayout('wide');
    onTestFinished(() => setChatLayout('stream'));
    const { container, unmount } = view({ history: [USER_MESSAGE, AGENT_MESSAGE] });
    expect(container.querySelector('[data-chat-layout="wide"]')).toHaveClass('chat-wide');
    expect(screen.getByRole('article', { name: 'Tin nhắn từ Trưởng vận hành kho' })).not.toHaveClass('msg-own');
    unmount();
    const empty = view({ history: [] });
    expect(empty.container.querySelector('[data-chat-layout="wide"]')).not.toHaveClass('chat-wide');
  });

  it('gộp tin liền nhau của cùng người trong 5 phút (không lặp đầu hàng); quá 5 phút thì có đầu hàng mới', () => {
    const at = (minute: number) => `2026-09-25T00:${String(minute).padStart(2, '0')}:00Z`;
    const history = [
      message({ message_id: 'm1', text: 'Mot', created_at: at(0) }),
      message({ message_id: 'm2', text: 'Hai', sequence: 2, created_at: at(3) }),
      message({ message_id: 'm3', text: 'Ba', sequence: 3, created_at: at(9) }),
    ];
    const { unmount } = view({ history });
    const rows = screen.getAllByRole('article', { name: 'Tin nhắn từ Trưởng vận hành kho' });
    expect(rows.map((row) => !!within(row).queryByTestId('message-head'))).toEqual([true, false, true]);
    // Kiểu Slack: mục sau của nhóm có giờ ở lề trái (hiện khi rê chuột), kể cả tin của mình.
    expect(rows[1].querySelector('.msg-gutter-time')).not.toBeNull();
    unmount();
    // Hai phía: tin của chính mình không có cột avatar nên không có giờ ở lề trái.
    setChatLayout('split');
    onTestFinished(() => setChatLayout('stream'));
    view({ history });
    expect(screen.getAllByRole('article', { name: 'Tin nhắn từ Trưởng vận hành kho' })[1].querySelector('.msg-gutter-time'))
      .toBeNull();
  });

  it('vạch "Tin mới" trước tin chưa đọc của người khác (đã đọc tới đâu nhớ theo trình duyệt)', () => {
    window.localStorage.setItem(`cai.chat.seen.${MANAGER}.conv-1`, '1');
    try {
      view({ history: [USER_MESSAGE, AGENT_MESSAGE] });
      const unread = screen.getByTestId('unread-divider');
      expect(unread).toHaveTextContent('Tin mới');
      expect(unread.compareDocumentPosition(screen.getByRole('article', { name: 'Tin nhắn từ Điều phối mẫu' }))
        & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
      // Đã xem tới tin mới nhất.
      expect(window.localStorage.getItem(`cai.chat.seen.${MANAGER}.conv-1`)).toBe('2');
    } finally {
      window.localStorage.removeItem(`cai.chat.seen.${MANAGER}.conv-1`);
    }
  });

  it('mở thẳng (view dựng lúc hội thoại chưa về, App giữ key): vạch "Tin mới" vẫn theo chỗ đã đọc lúc hội thoại về', () => {
    window.localStorage.setItem(`cai.chat.seen.${MANAGER}.conv-1`, '1');
    try {
      const { update } = view({ conversation: null, opening: true, history: [] });
      expect(screen.queryByTestId('unread-divider')).toBeNull();
      update({ history: [USER_MESSAGE, AGENT_MESSAGE] });
      expect(screen.getByTestId('unread-divider')).toHaveTextContent('Tin mới');
      expect(window.localStorage.getItem(`cai.chat.seen.${MANAGER}.conv-1`)).toBe('2');
    } finally {
      window.localStorage.removeItem(`cai.chat.seen.${MANAGER}.conv-1`);
    }
  });

  it('tin agent không bong bóng; tin người dùng cũng không bong bóng; thanh thao tác (chép, tải, xem các bước, ⋯) chỉ hiện khi rê chuột/focus', () => {
    stubFetch(() => undefined);
    view({ history: [USER_MESSAGE, FINAL_MESSAGE], requests: [REQUEST], runs: { 'run-1': run({ status: 'succeeded' }) } });
    const agent = screen.getByRole('article', { name: 'Tin nhắn từ Điều phối mẫu' });
    expect(agent.querySelector('.markdown')).toHaveClass('w-full');
    // Hàng icon thao tác dưới nội dung tin (kiểu Claude web — ẩn tới khi rê chuột/focus, CSS `.msg-actions`), vẫn Tab tới được.
    const toolbar = within(agent).getByRole('toolbar', { name: 'Thao tác với tin' });
    expect(toolbar).toHaveClass('msg-actions');
    expect(toolbar.parentElement).toHaveClass('msg-body');
    expect(within(toolbar).getByTestId('answer-actions')).toBeInTheDocument();
    expect(within(toolbar).getByRole('button', { name: 'Sao chép câu trả lời' })).toBeInTheDocument();
    expect(within(toolbar).getByRole('button', { name: 'Tải câu trả lời (.md)' })).toBeInTheDocument();
    // Mục B: lượt trò chuyện (không tool, không giao việc) không có dòng lượt; không còn nút "Xem các bước" (user bỏ cây
    // bước khỏi hội thoại 06/10).
    expect(screen.queryByTestId('activity-summary')).toBeNull();
    expect(within(toolbar).queryByRole('button', { name: 'Xem các bước' })).toBeNull();
    // Mục H: chi tiết vận hành của lượt (thời lượng, bước model, token) ở menu "⋯", không dưới câu trả lời.
    fireEvent.click(within(toolbar).getByRole('button', { name: 'Thêm' }));
    expect(screen.getByRole('dialog', { name: 'Chi tiết lượt' })).toBeInTheDocument();
    expect(screen.getByText('Xin chao').closest('[data-testid="message-text"]')).not.toHaveClass('rounded-[18px]');
    expect(screen.queryByText('Kết luận')).toBeNull();
  });

  it('lỗi của request nằm ngay dưới tin giao việc của request đó, không dồn xuống cuối', () => {
    const later = message({ message_id: 'msg-2', text: 'Tin sau', sequence: 3, request_id: 'req-2' });
    view({ history: [USER_MESSAGE, later], requests: [
      { ...REQUEST, status: 'failed', failure_code: 'attempts_exhausted' } as RequestView,
      { ...REQUEST, request_id: 'req-2', run_id: null, enqueue_sequence: 2 } as RequestView,
    ] });
    const notice = screen.getByRole('alert');
    expect(notice).toHaveTextContent('Yêu cầu dừng sau nhiều lần thử lỗi');
    const laterMessage = screen.getByText('Tin sau');
    expect(notice.compareDocumentPosition(laterMessage) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('vừa gửi, chưa có run: không có ba chấm (user bỏ 06/10); có run thì dòng "đang làm" đứng ngay sau tin của người gửi', () => {
    const { update } = view({ history: [USER_MESSAGE], requests: [{ ...REQUEST, run_id: null }] });
    expect(screen.queryByRole('status', { name: 'Agent đang suy nghĩ...' })).toBeNull();
    update(RUNNING);
    // Lượt đang chạy nằm trong luồng (không ở dải trên khung soạn); không có Điều hướng/Dừng.
    expect(screen.queryByRole('region', { name: 'Việc đang làm' })).toBeNull();
    const own = screen.getByRole('article', { name: 'Tin nhắn từ Trưởng vận hành kho' });
    const line = screen.getByTestId('live-turn-inline');
    expect(own.contains(line)).toBe(false);
    expect(own.compareDocumentPosition(line) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    // Spec 062 (D3): chưa có hoạt động nào → "Đang xem yêu cầu…".
    expect(within(line).getByTestId('activity-summary')).toHaveTextContent(/^Điều phối mẫuđang làm·Đang xem yêu cầu…$/);
    expect(within(line).getByTestId('activity-summary').querySelector('.working-dot')).not.toBeNull();
    expect(within(line).queryByRole('button', { name: /Điều hướng|Dừng/ })).toBeNull();
  });

  it('07/10: dòng "đang làm" đi theo cuối lượt như Claude — agent giao việc thì dòng xuống dưới tin giao việc', () => {
    stubFetch(() => undefined);
    const at = (minute: number) => `2026-09-25T00:0${minute}:00Z`;
    const working = {
      thread_id: 'asg-1', conversation_id: 'conv-1', parent_thread_id: null, depth: 0, root_run_id: 'run-1',
      request_id: 'req-1', parent_run_id: 'run-1', child_run_id: 'run-a', from_agent_ref: AGENT, to_agent_ref: 'stock-analyst',
      objective_preview: 'Doc so lieu kho', status: 'working', wait_reason: null, message_count: 1, created_at: at(1),
      updated_at: at(1), with_state: 'working', with_ref: null, result_preview: null,
    } as NonNullable<Props['threads']>[number];
    const delegation = message({ message_id: 'msg:run-1:delegation:asg-1', author_ref: AGENT, kind: 'delegation',
      sequence: 2, run_id: 'run-1', thread_id: 'asg-1', addressed_to: ['agent:stock-analyst'], text: 'Doc so lieu kho',
      created_at: at(1) });
    view({ history: [{ ...USER_MESSAGE, created_at: at(0) }, delegation], requests: [REQUEST],
      runs: { 'run-1': run({ status: 'waiting_children', child_refs: ['run-a'] }),
        'run-a': run({ run_id: 'run-a', agent_ref: 'stock-analyst' }) },
      threads: [working], onOpenThread: vi.fn() });
    const line = screen.getByTestId('live-turn-inline');
    const task = screen.getByTestId('task-line');
    expect(task.compareDocumentPosition(line) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getAllByTestId('live-turn-inline')).toHaveLength(1);
  });

  it('mục A: tin nhắc nhiều agent → mỗi agent một request; việc nào còn xếp hàng thì báo dưới tin', () => {
    const second = { ...REQUEST, request_id: 'req-2', run_id: null, status: 'queued', enqueue_sequence: 2,
      queue: { position: 1, ahead_request_id: 'req-0', ahead_status: 'running', ahead_active: true } } as unknown as RequestView;
    view({ history: [USER_MESSAGE], requests: [REQUEST, second], runs: { 'run-1': run() },
      outbox: [{ localId: 'o1', text: 'Xin chao', sentAt: '', messageId: 'msg-user', requestId: 'req-1',
        requestIds: ['req-1', 'req-2'] }] });
    expect(within(screen.getByRole('article', { name: 'Tin nhắn từ Trưởng vận hành kho' })).getByTestId('queued-notice'))
      .toHaveTextContent('Chờ · bắt đầu sau việc hiện tại');
  });
});

describe('ConversationView — tin nhắn của run con (Spec 037)', () => {
  const CHILD = 'sample-analyst';
  const QUESTION = 'Can kho nao va khoang ngay nao?';
  const HUMAN_REPLY = 'Kho A, tuan truoc';
  const root = run({ status: 'waiting_children', child_refs: ['run-child'] });
  // ID theo quy ước của platform: `msg:<run>:wait:<wait_id>:<revision>` (tin gắn đúng lần chờ của run).
  const question = message({ message_id: 'msg:run-child:wait:run-child:input:1:1', author_ref: CHILD, text: QUESTION,
    sequence: 2, run_id: 'run-child', kind: 'question', thread_id: 'asg-1' });
  const reply = message({ message_id: 'msg-r', text: HUMAN_REPLY, sequence: 3, request_id: null, run_id: 'run-child',
    thread_id: 'asg-1' });
  const history = [USER_MESSAGE, question, reply];
  const thread = {
    thread_id: 'asg-1', conversation_id: 'conv-1', parent_thread_id: null, depth: 0, root_run_id: 'run-1',
    request_id: 'req-1', parent_run_id: 'run-1', child_run_id: 'run-child', from_agent_ref: AGENT, to_agent_ref: CHILD,
    objective_preview: 'Doc so lieu kho', status: 'waiting_human', wait_reason: 'input', message_count: 2,
    created_at: '2026-09-25T00:00:00Z', updated_at: '2026-09-25T00:01:00Z', with_state: 'answer', with_ref: MANAGER,
    result_preview: null,
  } as const;

  it('câu agent con hỏi người ghi rõ agent nào hỏi ai; câu người trả lời ghi trả lời ai; link mở khung việc', () => {
    stubFetch(() => undefined);
    const onOpenThread = vi.fn();
    const waiting = run({ run_id: 'run-child', agent_ref: CHILD, status: 'waiting_human', wait_reason: 'input',
      wait_id: 'run-child:input:1', wait_revision: 1 });
    view({ history, requests: [REQUEST], runs: { 'run-1': root, 'run-child': waiting }, threads: [thread], onOpenThread });
    const asked = screen.getByRole('article', { name: 'Tin nhắn từ sample-analyst' });
    expect(within(asked).getByTestId('message-author')).toHaveTextContent('sample-analyst');
    expect(screen.getByTestId('asked-by')).toHaveTextContent('hỏi bạn');
    // Đang chờ chính viewer: thẻ "Cần bạn trả lời", nút Trả lời đưa con trỏ vào khung soạn.
    const card = screen.getByTestId('ask-card');
    expect(card).toHaveAttribute('data-active', 'true');
    expect(card).toHaveTextContent('Cần bạn trả lời');
    expect(card).toHaveTextContent(QUESTION);
    fireEvent.click(within(card).getByRole('button', { name: 'Trả lời' }));
    expect(screen.getByRole('combobox', { name: 'Trả lời câu hỏi của agent' })).toHaveFocus();
    expect(screen.getByText(HUMAN_REPLY)).toBeInTheDocument();
    // Nhãn của câu người đã trả lời; khung soạn không có dòng "Trả lời …" cho câu hỏi thường.
    expect(screen.getAllByText('Trả lời sample-analyst')).toHaveLength(1);
    expect(screen.queryByTestId('reply-to')).toBeNull();
    fireEvent.click(within(screen.getByTestId('asked-by')).getByRole('button', { name: 'Xem trao đổi' }));
    // Spec 055 §3: mở khung việc của agent con ngay trong hội thoại (không chuyển trang).
    expect(screen.getByRole('complementary', { name: 'Việc của agent' })).toBeInTheDocument();
    expect(onOpenThread).not.toHaveBeenCalled();
  });

  it('câu hỏi đã được trả lời: thẻ xám, không nút', () => {
    const answered = run({ run_id: 'run-child', agent_ref: CHILD, status: 'running' });
    view({ history, requests: [REQUEST], runs: { 'run-1': root, 'run-child': answered }, threads: [thread], onOpenThread: vi.fn() });
    const card = screen.getByTestId('ask-card');
    expect(card).toHaveAttribute('data-active', 'false');
    // Chỉ còn link mở luồng; không có nút hành động.
    expect(within(card).getAllByRole('button').map((button) => button.textContent)).toEqual(['Xem trao đổi']);
  });

  const at = (minute: number) => `2026-09-25T00:0${minute}:00Z`;
  const threadItem = (kind: string, author: string, text: string, extra: Record<string, unknown> = {}) => ({
    item_id: `${kind}-1`, kind, author_ref: author, text, created_at: at(1), message_id: null, source_refs: [],
    attachments: [], in_main_conversation: false, to_agent_ref: null, sub_thread_id: null, task_id: null,
    failure_code: null, ...extra,
  });
  const doneThread = { ...thread, created_at: at(1), status: 'done', wait_reason: null, with_state: 'synthesizing',
    with_ref: AGENT } as const;
  const doneRuns = { 'run-1': run({ status: 'succeeded', child_refs: ['run-child'] }),
    'run-child': run({ run_id: 'run-child', agent_ref: CHILD, status: 'succeeded' }) };
  const answer = message({ message_id: 'msg-a', author_ref: AGENT, text: REPLY_TEXT, sequence: 2, run_id: 'run-1',
    created_at: at(5) });
  const flow = [{ ...USER_MESSAGE, created_at: at(0) }, answer];
  const follows = (first: Element, second: Element) =>
    !!(first.compareDocumentPosition(second) & Node.DOCUMENT_POSITION_FOLLOWING);

  it('mục D: việc agent gốc giao là thẻ bước không số "tên ngắn · @con" (hội thoại cũ: theo lúc tạo assignment)', () => {
    const stub = stubFetch(() => undefined);
    view({ history: flow, requests: [REQUEST], runs: doneRuns, threads: [doneThread], onOpenThread: vi.fn() });
    const line = screen.getByTestId('task-line');
    // Spec 062 (D1, D5 sửa đổi 12/10): việc không gắn bước kế hoạch là thẻ bước không số — chỉ tên ngắn + @agent; không
    // brief, trạng thái, số bước, "N trả lời" (chỉ ở khung luồng).
    const stepCard = within(line).getByTestId('step-card');
    expect(within(stepCard).getByTestId('step-card-agent')).toHaveTextContent('@sample-analyst');
    expect(within(stepCard).getByTestId('step-card-title')).toHaveTextContent('Doc so lieu kho');
    expect(stepCard.textContent?.match(/^\d/)).toBeNull();
    expect(within(line).queryByTestId('task-status')).toBeNull();
    expect(line).not.toHaveTextContent(/trả lời|xong|Xem luồng/);
    // Tin giao việc là hàng tin của agent giao (đầu hàng: avatar · tên · giờ).
    expect(line.closest('.msg-row')).not.toBeNull();
    // Spec 062 (D19, D21): lượt đã xong không còn dòng "Chi tiết công việc"; agent con xong là một dòng vết tại lúc luồng
    // kết thúc — tin của người < tin giao việc < "@con xong · <việc>" < câu trả lời.
    expect(screen.queryByTestId('activity-summary')).toBeNull();
    expect(screen.queryByRole('region', { name: 'Hoạt động của Điều phối mẫu' })).toBeNull();
    const result = screen.getByTestId('trace-result');
    expect(result).toHaveTextContent(/^@sample-analystxong· Doc so lieu kho$/);
    expect(follows(screen.getByText('Xin chao'), line)).toBe(true);
    expect(follows(line, result)).toBe(true);
    expect(follows(result, screen.getByText(REPLY_TEXT))).toBe(true);
    // Bản Slack tối giản: không có dòng sự kiện "child-event" cũ; không tải việc khi chưa mở luồng.
    expect(screen.queryByTestId('child-event')).toBeNull();
    expect(stub.callsTo('/threads/asg-1')).toHaveLength(0);
  });

  it('Spec 055: tin giao việc đặt dòng việc đúng lúc giao; nhiều con song song là nhiều dòng liên tiếp', () => {
    stubFetch(() => undefined);
    // Không có vạch "Tin mới" (đã đọc tới đâu của test khác) chen giữa hai tin giao việc.
    window.localStorage.removeItem(`cai.chat.seen.${MANAGER}.conv-1`);
    const second = { ...doneThread, thread_id: 'asg-2', child_run_id: 'run-child-2', to_agent_ref: 'stock-analyst',
      objective_preview: 'Doc quy dinh' };
    const delegation = (thread: typeof doneThread | typeof second, sequence: number) => message({
      message_id: `msg:run-1:delegation:${thread.thread_id}`, author_ref: AGENT, kind: 'delegation', sequence,
      run_id: 'run-1', thread_id: thread.thread_id, addressed_to: [`agent:${thread.to_agent_ref}`],
      text: thread.objective_preview, created_at: at(1) });
    const note = message({ message_id: 'msg:run-1:progress:1', author_ref: AGENT, kind: 'progress', sequence: 2,
      run_id: 'run-1', created_at: at(1), text: 'Đang giao song song.' });
    // Assignment tạo sau (giờ DB lệch) nhưng dòng việc vẫn đứng tại tin giao việc.
    const late = [{ ...doneThread, created_at: at(4) }, { ...second, created_at: at(4) }];
    view({ history: [{ ...USER_MESSAGE, created_at: at(0) }, note, delegation(doneThread, 3), delegation(second, 4),
      { ...answer, sequence: 5 }], requests: [REQUEST], runs: doneRuns, threads: late, onOpenThread: vi.fn() });
    const lines = screen.getAllByTestId('task-line');
    expect(lines.map((line) => line.getAttribute('data-thread'))).toEqual(['asg-1', 'asg-2']);
    expect(within(lines[1]).getByTestId('step-card-title')).toHaveTextContent('Doc quy dinh');
    // Câu tổng quan đứng trước cả đợt giao việc và không lặp khi mở dòng lượt.
    const overview = screen.getByTestId('progress-note');
    expect(overview).toHaveTextContent('Đang giao song song.');
    expect(follows(screen.getByText('Xin chao'), overview)).toBe(true);
    expect(follows(overview, lines[0])).toBe(true);
    expect(screen.getAllByText('Đang giao song song.')).toHaveLength(1);
    // Spec 062 (D19): hai con xong là hai dòng vết, sau các tin giao việc; không còn dòng "Chi tiết công việc".
    const results = screen.getAllByTestId('trace-result');
    expect(results).toHaveLength(2);
    expect(follows(lines[1], results[0])).toBe(true);
    expect(screen.queryByTestId('activity-summary')).toBeNull();
    // Hai tin giao việc liền nhau của cùng agent trong 5 phút: một đầu hàng.
    expect(lines.map((line) => !!line.closest('.msg-head-row'))).toEqual([false, false]);
    // Tin giao việc chỉ hiện một lần (là chính hàng tin giao việc); dòng "xong" nhắc lại tên ngắn, không brief.
    expect(screen.getAllByText(/Doc so lieu kho/)).toHaveLength(2);
    expect(within(results[0]).getByText(/Doc so lieu kho/)).toBeInTheDocument();
  });

  it('wireframe 04/10: tiến độ/kết quả của con và hỏi cha chỉ nằm trong luồng — luồng chính chỉ có thẻ việc', () => {
    stubFetch(() => undefined);
    const childNote = (n: number, text: string) => message({ message_id: `msg:run-child:progress:${n}`,
      author_ref: CHILD, kind: 'progress', sequence: 2 + n, run_id: 'run-child', thread_id: 'asg-1',
      addressed_to: [`agent:${AGENT}`], text, created_at: at(2) });
    const askParent = message({ message_id: 'msg:run-child:ask-parent:1', author_ref: CHILD, kind: 'ask_parent',
      sequence: 5, run_id: 'run-child', thread_id: 'asg-1', addressed_to: [`agent:${AGENT}`], created_at: at(2),
      text: 'Lay so lieu ca sang hay ca chieu?' });
    const childResult = message({ message_id: 'msg:run-child:final', author_ref: CHILD, kind: 'result', sequence: 6,
      run_id: 'run-child', thread_id: 'asg-1', addressed_to: [`agent:${AGENT}`], created_at: at(3),
      text: 'So lieu kho a on dinh. Chi tiet dai phia sau.' });
    view({ history: [{ ...USER_MESSAGE, created_at: at(0) }, childNote(1, 'Dang doc sheet'), childNote(2, 'Dang doc bang doi xe'),
      askParent, childResult, { ...answer, sequence: 7 }], requests: [REQUEST], runs: doneRuns,
      threads: [{ ...doneThread, result_preview: 'So lieu kho a on dinh. Chi tiet dai phia sau.' }], onOpenThread: vi.fn() });
    expect(screen.queryByTestId('agent-dialogue')).toBeNull();
    expect(screen.queryByText(/Lay so lieu ca sang/)).toBeNull();
    expect(screen.queryByText(/Dang doc/)).toBeNull();
    // Kết quả của con chỉ trong luồng; luồng chính chỉ có thẻ việc + dòng vết "@con xong" (không còn dòng "Báo cáo xong").
    expect(screen.getByTestId('trace-result')).toHaveTextContent('xong');
    expect(screen.queryByText(/So lieu kho a on dinh/)).toBeNull();
    // Kết quả của con không phải câu trả lời của agent gốc (không thành tin agent đầy đủ).
    expect(screen.getAllByRole('article', { name: /^Tin nhắn từ / }).map((node) => node.getAttribute('aria-label')))
      .toEqual(['Tin nhắn từ Trưởng vận hành kho', 'Tin nhắn từ Điều phối mẫu']);
  });

  it('bấm dòng việc mở khung việc (brief, tin); "Mở toàn trang" sang route của việc; đóng được', async () => {
    const onOpenThread = vi.fn();
    stubFetch((url) => (url.includes('/conversations/conv-1/threads/asg-1') ? jsonResponse({ ...doneThread,
      objective: 'Doc so lieu kho (brief day du)', items: [
        threadItem('handoff', AGENT, 'Doc so lieu kho', { to_agent_ref: CHILD }),
        threadItem('progress', CHILD, 'Dang doc so lieu'),
        threadItem('result', CHILD, 'So lieu kho a on dinh'),
      ] }) : undefined));
    view({ history: flow, requests: [REQUEST], runs: doneRuns, threads: [doneThread], onOpenThread });
    fireEvent.click(within(screen.getByTestId('task-line')).getByRole('button'));
    const panel = screen.getByRole('complementary', { name: 'Việc của agent' });
    expect(await within(panel).findByTestId('task-brief')).toHaveTextContent('Doc so lieu kho (brief day du)');
    expect(within(panel).getAllByTestId('thread-item').map((node) => node.getAttribute('data-kind'))).toEqual(
      ['progress', 'result']);
    fireEvent.click(within(panel).getByRole('button', { name: 'Mở toàn trang' }));
    expect(onOpenThread).toHaveBeenCalledWith('conv-1', 'asg-1');
    fireEvent.click(within(panel).getByRole('button', { name: 'Đóng khung việc' }));
    expect(screen.queryByRole('complementary', { name: 'Việc của agent' })).toBeNull();
  });

  it('câu hỏi đang chờ chính viewer: khối thu gọn vẫn ghi "chờ bạn trả lời" (thẻ việc không có trạng thái)', () => {
    stubFetch(() => undefined);
    const waiting = run({ run_id: 'run-child', agent_ref: CHILD, status: 'waiting_human', wait_reason: 'input',
      wait_id: 'run-child:input:1', wait_revision: 1 });
    view({ history, requests: [REQUEST], runs: { 'run-1': root, 'run-child': waiting }, threads: [thread], onOpenThread: vi.fn() });
    // Phản hồi #13: "Đang chờ bạn trả lời"; đồng hồ tĩnh, không vòng quay.
    expect(screen.getByTestId('activity-summary')).toHaveTextContent('Đang chờ bạn trả lời');
    expect(screen.getByTestId('activity-summary').querySelector('.working-dot')).toBeNull();
    expect(within(screen.getByTestId('task-line')).queryByTestId('task-status')).toBeNull();
  });

  it('khung luồng: tiêu đề là agent nhận việc; việc đã xong → khung soạn gửi việc tiếp nối (`follow_up_assignment_id`)', async () => {
    const onFollowUpTask = vi.fn();
    stubFetch((url) => (url.includes('/conversations/conv-1/threads/asg-1') ? jsonResponse({ ...doneThread,
      objective: 'Doc so lieu kho', items: [threadItem('result', CHILD, 'So lieu kho a on dinh')] }) : undefined));
    view({ history: flow, requests: [REQUEST], runs: doneRuns, threads: [doneThread], onOpenThread: vi.fn(), onFollowUpTask });
    fireEvent.click(within(screen.getByTestId('task-line')).getByRole('button'));
    const panel = screen.getByRole('complementary', { name: 'Việc của agent' });
    expect(await within(panel).findByRole('heading', { name: 'Luồng · sample-analyst' })).toBeInTheDocument();
    expect(within(screen.getByTestId('task-line')).getByRole('button')).toHaveAttribute('aria-pressed', 'true');
    const composer = within(panel).getByTestId('thread-composer');
    expect(composer).toHaveAttribute('data-mode', 'followUp');
    // Việc đã xong: không có nút Dừng.
    expect(within(composer).queryByRole('button', { name: 'Dừng' })).toBeNull();
    fireEvent.change(within(composer).getByRole('textbox'), { target: { value: 'Xem them kho b' } });
    fireEvent.click(within(composer).getByRole('button', { name: 'Gửi việc tiếp nối' }));
    expect(onFollowUpTask).toHaveBeenCalledWith(expect.objectContaining({ thread_id: 'asg-1', to_agent_ref: CHILD }),
      'Xem them kho b');
  });

  // Nhắn tiếp trong luồng: request gốc mới cùng agent, mọi tin mang `follow_up_assignment_id` = assignment gốc.
  const followUpRequest = { ...REQUEST, request_id: 'req-f', run_id: 'run-f', enqueue_sequence: 2,
    follow_up_assignment_id: 'asg-1' } as RequestView;
  const followUpText = message({ message_id: 'msg-f-u', text: 'Xem them kho b', sequence: 3, request_id: 'req-f',
    follow_up_assignment_id: 'asg-1', created_at: at(6) });
  const followUpQuestion = message({ message_id: 'msg:run-f:wait:w:1', author_ref: CHILD, kind: 'question', sequence: 4,
    run_id: 'run-f', request_id: 'req-f', follow_up_assignment_id: 'asg-1', text: 'Kho b o dau?', created_at: at(7) });
  const followUpRun = run({ run_id: 'run-f', agent_ref: CHILD, status: 'waiting_human', wait_reason: 'input', wait_id: 'w',
    wait_revision: 1 });

  it('lượt nhắn tiếp: tin chỉ ở khung luồng (sau vạch "tiếp nối"); thẻ việc không có số trao đổi tiếp; trả lời trong khung luồng', async () => {
    const onReply = vi.fn();
    stubFetch((url) => (url.includes('/conversations/conv-1/threads/asg-1') ? jsonResponse({ ...doneThread,
      objective: 'Doc so lieu kho', items: [threadItem('result', CHILD, 'So lieu kho a on dinh')] }) : undefined));
    view({ history: [...flow, followUpText, followUpQuestion], requests: [{ ...REQUEST, status: 'finished' } as RequestView,
      followUpRequest], runs: { ...doneRuns, 'run-f': followUpRun }, threads: [doneThread], onOpenThread: vi.fn(),
      onFollowUpTask: vi.fn(), onReply });
    const log = screen.getByRole('log', { name: 'Nội dung cuộc trò chuyện' });
    expect(within(log).queryByText('Xem them kho b')).toBeNull();
    expect(within(log).queryByText('Kho b o dau?')).toBeNull();
    expect(within(screen.getByTestId('task-line')).queryByTestId('task-followups')).toBeNull();
    // Câu hỏi của lượt tiếp nối được trả lời trong khung luồng, không đổi khung soạn chính.
    expect(screen.getByRole('combobox', { name: 'Nhập yêu cầu gửi cho agent…' })).toBeInTheDocument();
    fireEvent.click(within(screen.getByTestId('task-line')).getByRole('button'));
    const panel = screen.getByRole('complementary', { name: 'Việc của agent' });
    expect(await within(panel).findByTestId('follow-up-separator')).toHaveTextContent('tiếp nối');
    expect(within(panel).getAllByTestId('follow-up-message').map((node) => node.getAttribute('data-kind')))
      .toEqual(['message', 'question']);
    expect(within(panel).getByText('Xem them kho b')).toBeInTheDocument();
    const composer = within(panel).getByTestId('thread-composer');
    expect(composer).toHaveAttribute('data-mode', 'reply');
    fireEvent.change(within(composer).getByRole('textbox'), { target: { value: 'Kho b o Ba Dinh' } });
    fireEvent.click(within(composer).getByRole('button', { name: 'Trả lời agent' }));
    expect(onReply).toHaveBeenCalledWith(followUpRun, 'Kho b o Ba Dinh');
  });

  it.each([
    ['follow_up_not_found', 404, 'Không tìm thấy việc gốc để nhắn tiếp.'],
    ['follow_up_agent_mismatch', 422, 'Chỉ nhắn tiếp được cho đúng agent của việc này.'],
    ['follow_up_not_finished', 409, 'Việc này chưa xong — hãy điều hướng thay vì nhắn tiếp.'],
    ['follow_up_not_readable', 403, 'Bạn không có quyền xem việc gốc nên không nhắn tiếp được.'],
  ])('lỗi nhắn tiếp %s: câu ngắn trong khung soạn của luồng, không thành banner ở luồng chính', async (code, status, text) => {
    stubFetch((url) => (url.includes('/conversations/conv-1/threads/asg-1') ? jsonResponse({ ...doneThread,
      objective: 'Doc so lieu kho', items: [] }) : undefined));
    const failure = new ApiError(status, { code, message: 'denied' });
    view({ history: flow, requests: [{ ...REQUEST, status: 'finished' } as RequestView], runs: doneRuns, threads: [doneThread],
      onOpenThread: vi.fn(), onFollowUpTask: vi.fn(), error: failure,
      outbox: [{ localId: 'o1', text: 'Xem them kho c', sentAt: '', error: failure, followUpAssignmentId: 'asg-1' }] });
    expect(within(screen.getByRole('log')).queryByText('Xem them kho c')).toBeNull();
    expect(screen.queryByText(/HTTP \d{3}/)).toBeNull();
    fireEvent.click(within(screen.getByTestId('task-line')).getByRole('button'));
    expect(await screen.findByTestId('follow-up-error')).toHaveTextContent(text);
    expect(screen.getByTestId('follow-up-pending')).toHaveTextContent('Xem them kho c');
  });
});

describe('ConversationView — hội thoại chính gọn (Spec 040)', () => {
  const CHILD = 'sample-analyst';
  const GRANDCHILD = 'sample-reader';
  const CALL = (n: number) => `${n}`.padStart(32, '0');
  const tool = (name: string, n: number) => ({
    source_id: `mcp:${name}:${CALL(n)}`, connection_ref: `mcp:${name}`, provider: 'mcp' as const,
    locator: `mcp://${name}/${CALL(n)}`, source_version: 'v1', content_hash: `h${n}`, citation_ref: `mcp:${name}:${CALL(n)}`,
    synthetic: false, access_ref: `tool:${name}`,
  });
  const corpus = (id: string) => ({ source_id: id, connection_ref: 'workspace_drive', provider: 'google' as const,
    locator: `google-drive://${id}`, source_version: 'v1', content_hash: id, citation_ref: id, synthetic: true, access_ref: id });
  const ROOT_CITED = tool('export_kho', 1);
  const CHILD_ONLY = [tool('drive_search', 2), tool('sheets_describe', 3), corpus('kho-quy-dinh')];
  const root = run({ status: 'succeeded', child_refs: ['run-child'] });
  const child = run({ run_id: 'run-child', agent_ref: CHILD, status: 'succeeded', has_sandbox: true, child_refs: ['run-grand'] });
  const grand = run({ run_id: 'run-grand', agent_ref: GRANDCHILD, status: 'succeeded' });
  const RUNS = { 'run-1': root, 'run-child': child, 'run-grand': grand };
  const thread = (id: string, from: string, to: string, childRun: string, parent: string, parentThread: string | null) => ({
    thread_id: id, conversation_id: 'conv-1', parent_thread_id: parentThread, depth: parentThread ? 1 : 0,
    root_run_id: 'run-1', request_id: 'req-1', parent_run_id: parent, child_run_id: childRun, from_agent_ref: from,
    to_agent_ref: to, objective_preview: 'Viec tong hop', status: 'done' as const, wait_reason: null, message_count: 1,
    created_at: '2026-09-25T00:00:00Z', updated_at: '2026-09-25T00:01:00Z', with_state: 'done' as const, with_ref: null,
    result_preview: null,
  });
  const THREADS = [thread('asg-1', AGENT, CHILD, 'run-child', 'run-1', null),
    thread('asg-2', CHILD, GRANDCHILD, 'run-grand', 'run-child', 'asg-1')];
  const answer = message({ message_id: 'msg-final', author_ref: AGENT, text: REPLY_TEXT, sequence: 2, run_id: 'run-1',
    kind: 'result', source_refs: [ROOT_CITED, ...CHILD_ONLY, ROOT_CITED],
    child_source_ids: CHILD_ONLY.map((source) => source.source_id) });

  it('mục "Dựa trên: …" dưới câu trả lời đang tắt (SHOW_ANSWER_DETAILS): không có nguồn/chi tiết, không id thô', () => {
    stubFetch(() => undefined);
    view({ history: [USER_MESSAGE, answer], requests: [REQUEST], runs: RUNS, threads: THREADS, onOpenThread: vi.fn() });
    expect(screen.queryByRole('group', { name: 'Chi tiết và nguồn của câu trả lời' })).toBeNull();
    expect(screen.queryByTestId('details-toggle')).toBeNull();
    expect(screen.queryByText(/Dựa trên:/)).toBeNull();
    expect(document.body).not.toHaveTextContent(/mcp:|drive_search|sheets_describe|kho-quy-dinh/);
  });

  it('sandbox của agent con không hiện ở hội thoại chính (không gọi API); chỉ có dòng việc cho agent con trực tiếp', () => {
    const stub = stubFetch(() => undefined);
    view({ history: [USER_MESSAGE, answer], requests: [REQUEST], runs: RUNS, threads: THREADS, onOpenThread: vi.fn() });
    expect(stub.callsTo('/sandbox-executions')).toHaveLength(0);
    expect(screen.queryByRole('region', { name: /Chạy code trong sandbox/ })).toBeNull();
    const lines = screen.getAllByTestId('task-line');
    expect(lines).toHaveLength(1);
    expect(lines[0]).toHaveTextContent(CHILD);
  });

  it('việc agent con giao tiếp nằm trong khung việc của agent con, mở tiếp trong cùng khung', async () => {
    const item = (id: string, kind: string, author: string, text: string, extra: Record<string, unknown> = {}) => ({
      item_id: id, kind, author_ref: author, text, created_at: '2026-09-25T00:00:00Z', message_id: null, source_refs: [],
      attachments: [], in_main_conversation: false, to_agent_ref: null, sub_thread_id: null, task_id: null,
      failure_code: null, ...extra,
    });
    stubFetch((url) => {
      if (url.includes('/threads/asg-1')) return jsonResponse({ ...THREADS[0], objective: 'Viec tong hop', items: [
        item('h1', 'handoff', AGENT, 'Viec tong hop', { to_agent_ref: CHILD }),
        item('d1', 'delegation', CHILD, 'Doc quy dinh', { to_agent_ref: GRANDCHILD, sub_thread_id: 'asg-2' }),
      ] });
      if (url.includes('/threads/asg-2')) return jsonResponse({ ...THREADS[1], objective: 'Doc quy dinh', items: [
        item('h2', 'handoff', CHILD, 'Doc quy dinh', { to_agent_ref: GRANDCHILD }),
        item('r2', 'result', GRANDCHILD, 'Quy dinh kho da doc'),
      ] });
      return undefined;
    });
    view({ history: [USER_MESSAGE, answer], requests: [REQUEST], runs: RUNS, threads: THREADS, onOpenThread: vi.fn() });
    fireEvent.click(within(screen.getByTestId('task-line')).getByRole('button'));
    const panel = screen.getByRole('complementary', { name: 'Việc của agent' });
    const nested = await within(panel).findByTestId('task-nested');
    expect(nested).toHaveTextContent(`${CHILD} → @${GRANDCHILD}`);
    fireEvent.click(nested);
    expect(await within(panel).findByText('Quy dinh kho da doc')).toBeInTheDocument();
    expect(within(panel).getByTestId('task-brief')).toHaveTextContent('Doc quy dinh');
  });

  describe('một khung bên phải', () => {
    const TASK = 'Việc của agent';
    const panes = () => screen.queryAllByRole('complementary');
    const renderWithThreads = () => {
      stubFetch(() => undefined);
      view({ history: [USER_MESSAGE, answer], requests: [REQUEST], runs: RUNS, threads: THREADS, onOpenThread: vi.fn() });
    };

    it('không còn bảng Tiến độ (20/10/2026): không có nút mở bảng', () => {
      renderWithThreads();
      expect(screen.queryByRole('button', { name: 'Hiện bảng tiến độ' })).toBeNull();
      expect(panes()).toHaveLength(0);
    });

    it('luồng mở từ chat: một khung, không có nút quay lại; ✕ đóng hẳn', () => {
      renderWithThreads();
      fireEvent.click(within(screen.getByTestId('task-line')).getByRole('button'));
      expect(panes()).toHaveLength(1);
      const task = screen.getByRole('complementary', { name: TASK });
      expect(within(task).queryByRole('button', { name: 'Quay lại Tiến độ' })).toBeNull();
      fireEvent.click(within(task).getByRole('button', { name: 'Đóng khung việc' }));
      expect(panes()).toHaveLength(0);
    });
  });

  it('khối hoạt động chỉ có bước của agent gốc; câu hỏi của agent cháu vẫn ở hội thoại chính', async () => {
    const at = (seconds: number) => new Date(Date.UTC(2026, 8, 29, 8, 0, seconds)).toISOString();
    const step = (runId: string, agent: string, extra: object) => ({ run_id: runId, agent_ref: agent, status: 'ok',
      step_no: 1, outcome_kind: null, reasoning_requested: false, reasoning_summary: null, started_at: at(0),
      finished_at: at(1), duration_ms: 1000, ...extra });
    stubFetch((url) => (url.includes('/runs/run-1/activity') ? jsonResponse({ run_id: 'run-1', root_run_id: 'run-1', items: [
      step('run-1', AGENT, { step_id: 'run-1:step:1', kind: 'model_step', outcome_kind: 'delegate' }),
      step('run-1', AGENT, { step_id: 'run-1:delegation:asg-1', kind: 'delegation', target_agent_ref: CHILD,
        child_run_id: 'run-child', objective_preview: 'Viec tong hop' }),
      step('run-child', CHILD, { step_id: 'run-child:step:1', kind: 'model_step', outcome_kind: 'tool_call' }),
      step('run-child', CHILD, { step_id: 'run-child:tool:1', kind: 'tool_call', tool_id: 'drive_search', args_preview: '{}' }),
      step('run-grand', GRANDCHILD, { step_id: 'run-grand:step:1', kind: 'model_step', status: 'error' }),
    ] }) : undefined));
    const waitingRoot = run({ status: 'waiting_children', child_refs: ['run-child'] });
    const waitingChild = run({ run_id: 'run-child', agent_ref: CHILD, status: 'waiting_children', child_refs: ['run-grand'] });
    const asking = run({ run_id: 'run-grand', agent_ref: GRANDCHILD, status: 'waiting_human', wait_reason: 'input',
      wait_id: 'run-grand:input:1', wait_revision: 1 });
    const question = message({ message_id: 'msg-q', author_ref: GRANDCHILD, text: 'Kho nao can doc?', sequence: 2,
      run_id: 'run-grand', kind: 'question', thread_id: 'asg-2' });
    view({ history: [USER_MESSAGE, question], requests: [REQUEST],
      runs: { 'run-1': waitingRoot, 'run-child': waitingChild, 'run-grand': asking }, threads: THREADS, onOpenThread: vi.fn() });
    expect(screen.getByText('Kho nao can doc?')).toBeInTheDocument();
    expect(within(screen.getByRole('article', { name: `Tin nhắn từ ${GRANDCHILD}` })).getByTestId('message-author'))
      .toHaveTextContent(GRANDCHILD);
    expect(screen.getByTestId('asked-by')).toHaveTextContent('hỏi bạn');
    // Mở khối: không còn cây bước "Xem các bước · N bước" (user yêu cầu 06/10).
    fireEvent.click(screen.getByTestId('activity-summary'));
    expect(screen.queryByTestId('timeline-summary')).toBeNull();
  });
});

describe('ConversationView — một khối hoạt động thu gọn cho mỗi request', () => {
  it('lượt đang chờ duyệt: một dòng lượt (không mở/thu); mục cần hành động (duyệt, hủy) vẫn hiện', async () => {
    const onOpenApproval = vi.fn();
    const stub = stubFetch((url) => (url.endsWith('/approvals/prop-1') ? jsonResponse(APPROVAL_VIEW) : undefined));
    const approval = run({ status: 'waiting_human', wait_reason: 'approval', wait_id: 'prop-1', wait_revision: 1,
      proposal_id: 'prop-1' });
    view({ history: [USER_MESSAGE], requests: [REQUEST], runs: { 'run-1': approval }, onCancelWaiting: vi.fn(), onOpenApproval });
    expect(screen.getAllByRole('region', { name: /^Hoạt động của / })).toHaveLength(1);
    // Spec 062 (D21): dòng lượt không còn mở ra "Chi tiết công việc".
    expect(screen.getByTestId('activity-summary')).not.toHaveAttribute('aria-expanded');
    expect(screen.getByTestId('activity-summary')).toHaveTextContent('Chờ bạn duyệt đề xuất');
    expect(screen.getByRole('button', { name: 'Hủy yêu cầu đang chờ' })).toBeInTheDocument();
    // Một nút duy nhất (ở dòng hoạt động), mở thẳng màn duyệt đầy đủ — không còn pop-up tối giản.
    fireEvent.click(screen.getByRole('button', { name: 'Mở yêu cầu duyệt' }));
    expect(onOpenApproval).toHaveBeenCalledWith('prop-1');
    expect(screen.queryByRole('dialog')).toBeNull();
    // Vết của lượt đọc dòng hoạt động một lần (nguồn chung); dòng lượt không tự đọc thêm.
    expect(stub.callsTo('/runs/run-1/activity')).toHaveLength(1);
  });

  it('run xong có câu trả lời: dòng "đang làm" biến mất, không còn dòng lượt trên câu trả lời (Spec 062 D21)', () => {
    stubFetch(() => undefined);
    const { update } = view(RUNNING);
    expect(screen.getByTestId('activity-summary')).toBeInTheDocument();
    update({ ...RUNNING, history: [USER_MESSAGE, FINAL_MESSAGE], runs: { 'run-1': run({ status: 'succeeded', version: 2 }) } });
    expect(screen.queryByRole('region', { name: 'Việc đang làm' })).toBeNull();
    expect(screen.queryByRole('region', { name: /^Hoạt động của / })).toBeNull();
    expect(screen.queryByTestId('activity-summary')).toBeNull();
    expect(screen.getByRole('article', { name: 'Tin nhắn từ Điều phối mẫu' })).toHaveTextContent(REPLY_TEXT);
  });
});

describe('ConversationView — sandbox chạy code (Spec 024)', () => {
  it('sửa đổi 12/10: run có has_sandbox không còn thẻ code dưới câu trả lời và không tự gọi API sandbox', async () => {
    const stub = stubFetch((url) => (url.includes('/runs/run-1/sandbox-executions') ? jsonResponse({
      run_id: 'run-1', items: [{ call_id: 'ci_1', source_id: 'sandbox:ci_1', agent_ref: AGENT, status: 'completed',
        code: 'print(1)', outputs: [{ type: 'logs', logs: '1' }], files: [], produced_files: [], duration_ms: 900,
        created_at: '2026-09-29T08:00:00Z', withheld: false }],
    }) : undefined));
    view({ history: [USER_MESSAGE, FINAL_MESSAGE], requests: [REQUEST],
      runs: { 'run-1': run({ status: 'succeeded', has_sandbox: true }) } });
    // Code + output chỉ xem ở dòng vết "Chạy code" (bấm dòng) — không còn thẻ dưới câu trả lời.
    expect(await screen.findByRole('article', { name: 'Tin nhắn từ Điều phối mẫu' })).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: /Chạy code trong sandbox/ })).toBeNull();
    expect(stub.callsTo('/sandbox-executions')).toHaveLength(0);
    stub.calls.length = 0;
    view({ history: [USER_MESSAGE], requests: [REQUEST], runs: { 'run-1': run({ run_id: 'run-1', status: 'succeeded', version: 2 }) } });
    // Run không chạy code: không dòng lượt, không gọi API sandbox.
    expect(screen.queryByTestId('activity-summary')).toBeNull();
    expect(stub.callsTo('/sandbox-executions')).toHaveLength(0);
    vi.unstubAllGlobals();
  });
});

describe('ConversationView — file đính kèm (Spec 026)', () => {
  it('nút ghim và kéo thả gọi onAttachFiles; chip đang tải chặn gửi; tin nhắn hiện file đính kèm', () => {
    const onAttachFiles = vi.fn();
    const withFile = message({ message_id: 'msg-file', attachments: [
      { file_id: 'cf_1', name: 'ton-kho.csv', mime_type: 'text/csv', kind: 'table', size_bytes: 12, deleted: true },
    ] });
    view({ history: [withFile], onAttachFiles, onRemoveAttachment: vi.fn(), uploading: true,
      attachments: [{ localId: 'a', name: 'ghi-chu.txt', size: 5, status: 'uploading', progress: 0.5 }] });
    expect(screen.getByText('ton-kho.csv').closest('li')).toHaveTextContent('file đã xóa');
    expect(screen.getByRole('progressbar', { name: 'Đang tải lên ghi-chu.txt' })).toBeInTheDocument();
    const input = screen.getByLabelText('Chọn file đính kèm') as HTMLInputElement;
    const file = new File(['x'], 'ton-kho.csv', { type: 'text/csv' });
    fireEvent.change(input, { target: { files: [file] } });
    expect(onAttachFiles).toHaveBeenLastCalledWith([file]);
    fireEvent.drop(screen.getByTestId('composer-dropzone'), { dataTransfer: { files: [file], types: ['Files'] } });
    expect(onAttachFiles).toHaveBeenCalledTimes(2);
    fireEvent.change(screen.getByRole('combobox', { name: 'Nhập yêu cầu gửi cho agent…' }), { target: { value: 'Tính tổng' } });
    expect(screen.getByRole('button', { name: 'Gửi' })).toBeDisabled();
  });

  it('dán ảnh hoặc tệp vào ô nhập = đính kèm, ảnh chụp màn hình có tên theo giờ dán; dán chữ thì vào ô như thường (CV-2)', () => {
    const onAttachFiles = vi.fn();
    view({ onAttachFiles, onRemoveAttachment: vi.fn() });
    const input = screen.getByRole('combobox', { name: 'Nhập yêu cầu gửi cho agent…' });
    const shot = new File(['png'], 'image.png', { type: 'image/png' });
    const sheet = new File(['a,b'], 'so-lieu.csv', { type: 'text/csv' });
    const pasted = fireEvent.paste(input, { clipboardData: { files: [shot, sheet], getData: () => '' } });
    expect(pasted).toBe(false);
    const [files] = onAttachFiles.mock.calls[0] as [File[]];
    expect(files.map((file) => file.name)).toEqual([expect.stringMatching(/^pasted-\d{8}-\d{6}\.png$/), 'so-lieu.csv']);
    expect(files[0].type).toBe('image/png');
    expect(fireEvent.paste(input, { clipboardData: { files: [], getData: () => 'chữ thường' } })).toBe(true);
    expect(onAttachFiles).toHaveBeenCalledTimes(1);
  });
});

describe('ConversationView — cuộn và khung soạn', () => {
  /** Vùng cuộn giả kích thước (jsdom không layout): cao 1000, khung nhìn 400. */
  function fakeScroller() {
    const scroller = screen.getByRole('log').parentElement!;
    Object.defineProperty(scroller, 'scrollHeight', { configurable: true, value: 1000 });
    Object.defineProperty(scroller, 'clientHeight', { configurable: true, value: 400 });
    const scrollTo = vi.fn();
    scroller.scrollTo = scrollTo as unknown as typeof scroller.scrollTo;
    const scrollAt = (top: number) => { scroller.scrollTop = top; fireEvent.scroll(scroller); };
    return { scrollTo, scrollAt };
  }

  it('đang cuộn lên đọc tin cũ: poll cập nhật run hay tin mới không kéo xuống; nút ↓ đưa về đáy', () => {
    const { update } = view(RUNNING);
    const { scrollTo, scrollAt } = fakeScroller();
    scrollAt(600);
    expect(screen.queryByRole('button', { name: 'Cuộn xuống tin mới nhất' })).toBeNull();
    scrollAt(100);
    update({ ...RUNNING, runs: { 'run-1': run({ version: 2 }) } });
    update({ ...RUNNING, history: [USER_MESSAGE, FINAL_MESSAGE], runs: { 'run-1': run({ status: 'succeeded', version: 3 }) } });
    expect(scrollTo).not.toHaveBeenCalled();

    // Kiểu Slack: tin mới tới khi đang đọc tin cũ thì nút ↓ thành "N tin mới".
    fireEvent.click(screen.getByRole('button', { name: '1 tin mới' }));
    expect(scrollTo).toHaveBeenCalledWith({ top: 1000, behavior: 'smooth' });
  });

  it('hội thoại riêng không có hàng đầu trang riêng (không còn thanh trên cùng); menu "+" của ô soạn có "Chọn skill", không có "@"', () => {
    const agents = [{ agent_id: AGENT, name: 'Điều phối mẫu', description: 'Điều phối việc kho' },
      { agent_id: 'stock-analyst', name: 'Phân tích mẫu', description: '' }];
    view({ ...RUNNING, agentOptions: agents });
    expect(screen.queryByTestId('direct-header')).toBeNull();
    const input = screen.getByRole('combobox') as HTMLTextAreaElement;
    const toolbar = screen.getByTestId('composer-dropzone');
    // "@" và "/" nằm trong menu "+", không thành nút riêng trên thanh công cụ.
    expect(within(toolbar).getAllByRole('button').map((button) => button.getAttribute('aria-label')))
      .not.toContain('Chọn skill');
    const openMenu = () => fireEvent.click(within(toolbar).getByRole('button', { name: 'Mở công cụ soạn tin' }));
    openMenu();
    fireEvent.click(screen.getByRole('menuitem', { name: /Chọn skill/ }));
    expect(input.value).toBe('/');
    // Có chữ thì "/" không chèn được (menu skill chỉ mở khi "/" đứng đầu ô trống).
    openMenu();
    expect(screen.getByRole('menuitem', { name: /Chọn skill/ })).toBeDisabled();
    // Chat riêng không nhắc agent: không có mục "@" trong menu, gợi ý ô soạn không nhắc "@", gõ "@" không mở danh sách.
    expect(screen.queryByRole('menuitem', { name: /Nhắc agent hoặc người/ })).toBeNull();
    fireEvent.change(input, { target: { value: '' } });
    expect(input.placeholder).not.toContain('@');
    fireEvent.change(input, { target: { value: '@' } });
    expect(screen.queryByRole('listbox')).toBeNull();
  });

  it('ở đáy thì tin mới tự cuộn theo; tự gửi tin thì luôn về đáy', () => {
    const onSendMessage = vi.fn();
    const { update } = view({ ...RUNNING, onSendMessage });
    const { scrollTo, scrollAt } = fakeScroller();
    scrollAt(600);
    update({ ...RUNNING, onSendMessage, history: [USER_MESSAGE, FINAL_MESSAGE] });
    expect(scrollTo).toHaveBeenCalledTimes(1);

    scrollAt(100);
    fireEvent.change(screen.getByRole('combobox', { name: 'Nhập yêu cầu gửi cho agent…' }), { target: { value: 'tiep' } });
    fireEvent.click(screen.getByRole('button', { name: 'Gửi' }));
    expect(onSendMessage).toHaveBeenCalledWith('tiep');
    expect(scrollTo).toHaveBeenCalledTimes(2);
  });

  it('màn trống: không còn thẻ gợi ý; câu chào có tên agent nằm giữa mascot và khung soạn, cố định theo agent', () => {
    const { unmount } = view({});
    expect(screen.queryByRole('button', { name: /Đặt câu hỏi|Lập kế hoạch|Phân tích dữ liệu|Sử dụng công cụ/ })).toBeNull();
    const greeting = screen.getByTestId('empty-greeting');
    expect(greeting).toHaveTextContent('Điều phối mẫu');
    const first = greeting.textContent;
    unmount();
    view({});
    expect(screen.getByTestId('empty-greeting').textContent).toBe(first);
  });

  it('Spec 140 §1 (ON-4, ON-8): agent tự giới thiệu và gợi ý việc từ Template; bấm gợi ý chỉ điền ô nhập', () => {
    const onSendMessage = vi.fn();
    const agents = [{ ...AGENTS[0], description: 'Phân rã yêu cầu, giao specialist', starters: ['Rà soát kho A tuần này'] },
      AGENTS[1]];
    render(<WithDirectory value={directoryValue({ agents })}><ConversationView {...props({ onSendMessage })} /></WithDirectory>);
    expect(screen.getByTestId('empty-intro')).toHaveTextContent('Việc tôi làm: Phân rã yêu cầu, giao specialist');
    const group = screen.getByRole('group', { name: 'Gợi ý để bắt đầu' });
    fireEvent.click(within(group).getByRole('button', { name: 'Rà soát kho A tuần này' }));
    const input = screen.getByRole('combobox', { name: 'Nhập yêu cầu gửi cho agent…' }) as HTMLTextAreaElement;
    expect(input.value).toBe('Rà soát kho A tuần này');
    expect(onSendMessage).not.toHaveBeenCalled();
  });

  it('phòng trống: gợi ý của lead agent điền cả @lead để gửi thành yêu cầu', () => {
    const onSendMessage = vi.fn();
    const starter = 'Kiểm tra đội xe chưa sẵn sàng';
    const agents = [{ ...AGENTS[0], starters: [starter] }, AGENTS[1]];
    const roomConversation = { conversation_id: 'conv-1', target_agent_id: AGENT,
      created_at: '2026-09-25T00:00:00Z', title: null, version: 1, kind: 'room', room_id: 'phong-mau' } as Props['conversation'];
    const room = { room_id: 'phong-mau', name: 'Phòng mẫu', lead_agent_id: AGENT, agent_ids: ['stock-analyst'],
      conversation_id: 'conv-1', members: [] } as unknown as Props['room'];
    render(<WithDirectory value={directoryValue({ agents })}><ConversationView {...props({ conversation: roomConversation,
      room, agentOptions: agents, onSendMessage })} /></WithDirectory>);

    const group = screen.getByRole('group', { name: 'Gợi ý để bắt đầu' });
    fireEvent.click(within(group).getByRole('button', { name: starter }));
    const input = screen.getByRole('combobox', { name: 'Nhắn #Phòng mẫu — gõ @ để giao việc cho agent' }) as HTMLTextAreaElement;
    expect(input.value).toBe(`@Điều phối mẫu ${starter}`);
    expect(onSendMessage).not.toHaveBeenCalled();

    fireEvent.submit(input.closest('form')!);
    expect(onSendMessage).toHaveBeenCalledWith(`@Điều phối mẫu ${starter}`, [`agent:${AGENT}`]);
  });

  it('phòng đã có tin: vẫn giữ gợi ý của lead agent để dùng lại', () => {
    const starter = 'Kiểm tra đội xe chưa sẵn sàng';
    const agents = [{ ...AGENTS[0], starters: [starter] }, AGENTS[1]];
    const roomConversation = { conversation_id: 'conv-1', target_agent_id: AGENT,
      created_at: '2026-09-25T00:00:00Z', title: null, version: 1, kind: 'room', room_id: 'phong-mau' } as Props['conversation'];
    const room = { room_id: 'phong-mau', name: 'Phòng mẫu', lead_agent_id: AGENT, agent_ids: ['stock-analyst'],
      conversation_id: 'conv-1', members: [] } as unknown as Props['room'];
    render(<WithDirectory value={directoryValue({ agents })}><ConversationView {...props({ conversation: roomConversation,
      room, agentOptions: agents, history: [USER_MESSAGE] })} /></WithDirectory>);

    expect(within(screen.getByRole('group', { name: 'Gợi ý để bắt đầu' }))
      .getByRole('button', { name: starter })).toBeInTheDocument();
  });

  it('đang mở hội thoại có sẵn (deep link): khung chờ dạng hàng tin, không hiện màn trống', () => {
    const { update } = view({ opening: true });
    expect(screen.getByTestId('conversation-loading')).toHaveTextContent('Đang tải cuộc trò chuyện…');
    expect(screen.queryByTestId('empty-greeting')).toBeNull();
    update({ opening: false, history: [USER_MESSAGE] });
    expect(screen.queryByTestId('conversation-loading')).toBeNull();
  });

  it('menu "+" chỉ có mục dùng được: không đính kèm được thì không có "Đính kèm"/"File của hội thoại"', () => {
    const items = () => screen.getAllByRole('menuitem').map((item) => item.textContent);
    const { unmount } = view({ history: [USER_MESSAGE] });
    fireEvent.click(screen.getByRole('button', { name: 'Mở công cụ soạn tin' }));
    expect(items()).toEqual(['Chọn skill']);
    unmount();
    view({ history: [USER_MESSAGE], onAttachFiles: vi.fn() });
    fireEvent.click(screen.getByRole('button', { name: 'Mở công cụ soạn tin' }));
    expect(screen.getByRole('menuitem', { name: 'Đính kèm' })).toBeEnabled();
    expect(screen.getByRole('menuitem', { name: 'File của cuộc trò chuyện' })).toBeInTheDocument();
    expect(items()).toEqual(['Đính kèm', 'File của cuộc trò chuyện', 'Chọn skill']);
  });

  it('phần tạm khi stream render markdown như tin thật, con trỏ nằm cuối', () => {
    const { push } = streamingView(RUNNING);
    push({ seq: 0, delta: 'So lieu **on dinh**' });
    expect(within(draft()!).getByText('on dinh').tagName).toBe('STRONG');
    expect(screen.getByTestId('answer-cursor').parentElement?.tagName).toBe('P');
  });

  it('15/10: con trỏ nằm trong mục cuối của danh sách (không rơi xuống dòng riêng); markdown dở được vá tạm', () => {
    const { push } = streamingView(RUNNING);
    push({ seq: 0, delta: '1. **Lap lich** theo km\n2. **Kiem tra' });
    const items = within(draft()!).getAllByRole('listitem');
    expect(items).toHaveLength(2);
    expect(screen.getByTestId('answer-cursor').closest('li')).toBe(items[1]);
    expect(within(items[1]).getByText('Kiem tra').tagName).toBe('STRONG');
  });
});

/** Màn hội thoại trong provider ghim thật (như App): trạng thái ghim lấy từ `/agent-pins` (fetch được stub). */
function PinsProvider({ children }: { children: React.ReactNode }) {
  return <PinnedAgentsContext.Provider value={usePinnedAgentsState(MANAGER)}>{children}</PinnedAgentsContext.Provider>;
}

function pinView(initial: Partial<Props>) {
  const tree = (next: Partial<Props>) => (
    <WithDirectory><PinsProvider><ConversationView {...props(next)} /></PinsProvider></WithDirectory>
  );
  const utils = render(tree(initial));
  return { ...utils, update: (next: Partial<Props>) => utils.rerender(tree(next)) };
}

describe('ConversationView — khung soạn không có bộ chọn agent', () => {
  const OPTIONS = [
    { agent_id: 'sample-orchestrator', name: 'Điều phối mẫu', description: '' },
    { agent_id: 'stock-analyst', name: 'Phân tích số liệu kho', description: '' },
  ];

  it('hội thoại mới: không có bộ chọn agent đích cạnh nút gửi', async () => {
    const stub = stubFetch((url) => (url.includes('/agent-pins') ? jsonResponse({ agent_ids: [], max_pins: 5 }) : undefined));
    pinView({ conversation: null, agentOptions: OPTIONS, targetAgentId: 'sample-orchestrator' });
    await waitFor(() => expect(stub.callsTo('/agent-pins').length).toBeGreaterThan(0));
    expect(screen.queryByRole('button', { name: 'Agent đích' })).not.toBeInTheDocument();
  });
});

describe('Spec 042: kế hoạch trong hội thoại chính', () => {
  const PLAN_TEXT = 'sample-orchestrator đề xuất kế hoạch: Rà soát mẫu\n1. Đọc số liệu — stock-analyst\nDuyệt, sửa hoặc yêu cầu lập lại.';

  it('run có kế hoạch: thẻ kế hoạch thay cho tin kế hoạch, tại đúng chỗ của tin (không lặp các bước bằng chữ)', async () => {
    const waiting = run({ status: 'waiting_human', wait_reason: 'approval', wait_id: 'run-1:plan', wait_revision: 1,
      proposal_id: 'run-1:plan', has_plan: true });
    const planMessage = message({ message_id: 'msg:run-1:proposal:run-1:plan:1', author_ref: AGENT, text: PLAN_TEXT,
      sequence: 2, run_id: 'run-1', kind: 'approval' });
    const stub = stubFetch((url) => (url.includes('/runs/run-1/plan') ? jsonResponse({
      run_id: 'run-1', agent_ref: AGENT, plan_id: 'run-1:plan', status: 'proposed', approved: null,
      pending: { revision: 1, title: 'Rà soát mẫu', scope: '', steps: [{ step_id: 's1', number: 1, title: 'Đọc số liệu',
        agent_ref: 'stock-analyst', expected_output: '', status: 'pending' }], assumptions: [], open_questions: [],
        edited: false, approval: null, diff: null },
      pending_decision: { proposal_id: 'run-1:plan', revision: 1, version: 2, expires_at: '2030-01-01T00:00:00Z',
        approver_ref: MANAGER, can_decide: true, allowed_agents: [AGENT, 'stock-analyst'] },
      decisions: [], updated_at: '2030-01-01T00:00:00Z',
    }) : undefined));
    view({ history: [USER_MESSAGE, planMessage], requests: [REQUEST], runs: { 'run-1': waiting } });
    const card = await screen.findByRole('region', { name: 'Kế hoạch: Rà soát mẫu' });
    // Spec 054 §6, AC 10: có thẻ kế hoạch thì không có tin lặp kế hoạch (kể cả dòng đầu có agent_id).
    expect(screen.queryByText(/đề xuất kế hoạch/)).toBeNull();
    expect(screen.queryByText(/1\. Đọc số liệu — stock-analyst/)).toBeNull();
    expect(screen.queryByRole('article', { name: 'Tin nhắn từ Điều phối mẫu' })).toBeNull();
    // Thẻ nằm theo dòng thời gian: sau tin giao việc, trước khối hoạt động (khối đứng dưới mục mới nhất của tiến trình
    // chỉ khi tiến trình tiếp tục; thẻ đang chờ duyệt là mục cuối).
    const userBubble = screen.getByText('Xin chao');
    expect(userBubble.compareDocumentPosition(card) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(stub.callsTo('/runs/run-1/plan')[0].headers['X-Dev-User']).toBe(MANAGER);
  });

  it('run không có kế hoạch: không có thẻ kế hoạch, không gọi API kế hoạch', () => {
    const stub = stubFetch(() => undefined);
    view({ history: [USER_MESSAGE, AGENT_MESSAGE], requests: [REQUEST], runs: { 'run-1': run({ status: 'succeeded' }) } });
    expect(screen.queryByTestId('plan-card')).toBeNull();
    expect(stub.callsTo('/plan')).toHaveLength(0);
  });
});

describe('Spec 045: tạm dừng và đổi hướng', () => {
  const composer = (name = 'Nhập yêu cầu gửi cho agent…') => screen.getByRole('combobox', { name });
  const PAUSED_RUN = run({ status: 'waiting_human', wait_reason: 'paused', wait_id: 'run-1:paused:1', wait_revision: 1 });

  it('request của viewer đang chạy: ô trống thì nút gửi là nút Dừng (như Esc); Esc vẫn tạm dừng; gõ chữ thì gửi tiếp được', () => {
    const onPauseRequest = vi.fn();
    const onSendMessage = vi.fn();
    view({ ...RUNNING, onPauseRequest, onSendMessage });
    fireEvent.click(screen.getByRole('button', { name: 'Dừng agent (Esc)' }));
    expect(onPauseRequest).toHaveBeenCalledWith(REQUEST);
    onPauseRequest.mockClear();
    const input = composer();
    input.focus();
    fireEvent.keyDown(input, { key: 'Escape' });
    expect(onPauseRequest).toHaveBeenCalledWith(REQUEST);

    fireEvent.change(composer(), { target: { value: 'tin tiếp theo' } });
    expect(screen.queryByRole('button', { name: 'Dừng agent (Esc)' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Gửi' }));
    expect(onSendMessage).toHaveBeenCalledWith('tin tiếp theo');
  });

  it('Spec 062 (D12): hai việc của viewer đang chạy — Esc không tạm dừng việc nào', () => {
    const onPauseRequest = vi.fn();
    const second = { ...REQUEST, request_id: 'req-2', run_id: 'run-2', enqueue_sequence: 2 } as RequestView;
    view({ ...RUNNING, requests: [REQUEST, second], runs: { ...RUNNING.runs, 'run-2': run({ run_id: 'run-2' }) },
      onPauseRequest });
    const input = composer();
    input.focus();
    fireEvent.keyDown(input, { key: 'Escape' });
    expect(onPauseRequest).not.toHaveBeenCalled();
    // Không biết dừng việc nào: không có nút Dừng.
    expect(screen.queryByRole('button', { name: 'Dừng agent (Esc)' })).toBeNull();
  });

  it('không có gì đang chạy, hoặc request của người khác: giữ nút gửi, Esc không làm gì', () => {
    const onPauseRequest = vi.fn();
    const { update } = view({ history: [USER_MESSAGE, FINAL_MESSAGE], requests: [{ ...REQUEST, status: 'finished' }],
      runs: { 'run-1': run({ status: 'succeeded' }) }, onPauseRequest });
    expect(screen.queryByRole('button', { name: 'Dừng agent (Esc)' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Gửi' })).toBeInTheDocument();
    fireEvent.keyDown(composer(), { key: 'Escape' });
    update({ ...RUNNING, requests: [{ ...REQUEST, requester_id: 'user-khac' }], onPauseRequest });
    expect(screen.queryByRole('button', { name: 'Dừng agent (Esc)' })).toBeNull();
    fireEvent.keyDown(document.body, { key: 'Escape' });
    expect(onPauseRequest).not.toHaveBeenCalled();
  });

  it('Esc tạm dừng khi focus trong hội thoại; không lấy Esc khi dialog mở hoặc focus ở ngoài', () => {
    const onPauseRequest = vi.fn();
    view({ ...RUNNING, onPauseRequest });
    const input = composer();
    input.focus();
    fireEvent.keyDown(input, { key: 'Escape' });
    expect(onPauseRequest).toHaveBeenCalledTimes(1);

    const dialog = document.createElement('div');
    dialog.setAttribute('role', 'dialog');
    document.body.appendChild(dialog);
    fireEvent.keyDown(input, { key: 'Escape' });
    dialog.remove();
    const outside = document.createElement('button');
    document.body.appendChild(outside);
    outside.focus();
    fireEvent.keyDown(outside, { key: 'Escape' });
    outside.remove();
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(onPauseRequest).toHaveBeenCalledTimes(1);
  });

  it('issue #169: việc của viewer chờ thử lại sau lượt lỗi: nút Dừng và Esc hủy việc; việc khác đang chạy thì Dừng tạm dừng việc đó', () => {
    const onPauseRequest = vi.fn();
    const onCancelQueued = vi.fn();
    const retrying = { ...REQUEST, status: 'queued', run_id: null, next_attempt_at: '2030-01-01T00:05:00Z' } as RequestView;
    const { update } = view({ history: [USER_MESSAGE], requests: [retrying], runs: {}, onPauseRequest, onCancelQueued });
    expect(screen.getByText(/sẽ thử lại lúc/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Dừng agent (Esc)' }));
    expect(onCancelQueued).toHaveBeenCalledWith(retrying);
    const input = composer();
    input.focus();
    fireEvent.keyDown(input, { key: 'Escape' });
    expect(onCancelQueued).toHaveBeenCalledTimes(2);
    expect(onPauseRequest).not.toHaveBeenCalled();

    // Việc xếp hàng thường (không chờ thử lại) hoặc của người khác: không có nút Dừng.
    update({ history: [USER_MESSAGE], requests: [{ ...retrying, next_attempt_at: null }], runs: {}, onPauseRequest,
      onCancelQueued });
    expect(screen.queryByRole('button', { name: 'Dừng agent (Esc)' })).toBeNull();
    update({ history: [USER_MESSAGE], requests: [{ ...retrying, requester_id: 'user-khac' }], runs: {}, onPauseRequest,
      onCancelQueued });
    expect(screen.queryByRole('button', { name: 'Dừng agent (Esc)' })).toBeNull();

    // Một việc khác của viewer đang chạy: Dừng vẫn là tạm dừng việc đang chạy.
    const second = { ...REQUEST, request_id: 'req-2', enqueue_sequence: 2 } as RequestView;
    update({ history: [USER_MESSAGE], requests: [retrying, second], runs: { 'run-1': run() }, onPauseRequest,
      onCancelQueued });
    fireEvent.click(screen.getByRole('button', { name: 'Dừng agent (Esc)' }));
    expect(onPauseRequest).toHaveBeenCalledWith(second);
    expect(onCancelQueued).toHaveBeenCalledTimes(2);
  });

  it('Spec 085: tin của system:<org> mở lượt kết quả việc là dòng hệ thống mờ, có link mở việc', () => {
    const onOpenTaskId = vi.fn();
    const line = 'Trưởng nhóm vận hành đã báo xong việc «Khắc phục thiết bị».';
    const system = message({ message_id: 'msg-system', author_ref: 'system:org-1', text: line, sequence: 3,
      request_id: 'req-2' });
    const resultTurn = { ...REQUEST, request_id: 'req-2', enqueue_sequence: 2, status: 'queued', run_id: null,
      task_number: 2, result_task_id: 'task-9' } as RequestView;
    view({ history: [USER_MESSAGE, AGENT_MESSAGE, system], requests: [{ ...REQUEST, status: 'finished' }, resultTurn],
      runs: {}, onOpenTaskId });
    const note = screen.getByTestId('system-note');
    expect(note).toHaveTextContent(line);
    // Không phải bong bóng tin của người: không có tên/ref thô của principal hệ thống.
    expect(screen.queryByText(/system:org-1/)).toBeNull();
    fireEvent.click(within(note).getByRole('button', { name: 'Xem việc' }));
    expect(onOpenTaskId).toHaveBeenCalledWith('task-9');
  });

  it('đang dừng: báo "Đang dừng…", nút Dừng khóa, không gửi được', () => {
    const onPauseRequest = vi.fn();
    view({ ...RUNNING, requests: [{ ...REQUEST, pause_state: 'pausing' }], onPauseRequest });
    expect(screen.getByText(/^Đang dừng…/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Đang dừng…' })).toBeDisabled();
    fireEvent.change(composer(), { target: { value: 'tin tiếp theo' } });
    expect(screen.getByRole('button', { name: 'Gửi' })).toBeDisabled();
  });

  it('đã dừng: Tiếp tục không chỉ dẫn, chữ gửi đi là chỉ dẫn (không tạo tin mới), vẫn hủy được', () => {
    const onResumeRequest = vi.fn();
    const onSendMessage = vi.fn();
    const onCancelWaiting = vi.fn();
    const paused = { ...REQUEST, pause_state: 'paused' } as RequestView;
    view({ history: [USER_MESSAGE], requests: [paused], runs: { 'run-1': PAUSED_RUN }, onPauseRequest: vi.fn(),
      onResumeRequest, onSendMessage, onCancelWaiting });
    expect(screen.getByText(/^Đã tạm dừng\./)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Tạm dừng' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Tiếp tục' }));
    expect(onResumeRequest).toHaveBeenLastCalledWith(paused);

    fireEvent.change(composer('Nhập chỉ dẫn mới cho agent…'), { target: { value: 'Chỉ xét kho B' } });
    fireEvent.click(screen.getByRole('button', { name: 'Gửi chỉ dẫn và tiếp tục' }));
    expect(onResumeRequest).toHaveBeenLastCalledWith(paused, 'Chỉ xét kho B');
    expect(onSendMessage).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Hủy yêu cầu đang chờ' })).toBeInTheDocument();
  });

  it('đã dừng: dòng trạng thái ghi "Đã tạm dừng từ <thời gian>" (tạm dừng không hết hạn, 02/10/2026)', () => {
    const pausedAt = '2026-10-02T03:04:00Z';
    const paused = { ...REQUEST, pause_state: 'paused', paused_at: pausedAt } as RequestView;
    view({ history: [USER_MESSAGE], requests: [paused], runs: { 'run-1': PAUSED_RUN }, onPauseRequest: vi.fn(),
      onResumeRequest: vi.fn() });
    expect(screen.getByText(`Đã tạm dừng từ ${formatPausedSince(pausedAt, 'vi')}. Nhập chỉ dẫn để agent làm tiếp theo hướng mới, hoặc bấm Tiếp tục.`))
      .toBeInTheDocument();
  });

  it('tin đang xếp hàng sau request đã dừng ghi rõ lý do', () => {
    const QUEUED = message({ message_id: 'msg-q', request_id: 'req-2', sequence: 3, text: 'Tin sau' });
    view({ history: [USER_MESSAGE, QUEUED], runs: { 'run-1': PAUSED_RUN }, requests: [{ ...REQUEST, pause_state: 'paused' },
      { ...REQUEST, request_id: 'req-2', status: 'queued', run_id: null, enqueue_sequence: 2,
        queue: { position: 1, ahead_active: true, ahead_request_id: 'req-1', ahead_status: 'waiting_human',
          wait_reason: 'paused', waiting_on_viewer: true, proposal_id: null, question_message_id: null } } as RequestView] });
    expect(screen.getByText('Đang xếp hàng sau yêu cầu trước — yêu cầu trước đang tạm dừng')).toBeInTheDocument();
  });
});

describe('Spec 051: run chờ provider model', () => {
  const RESUME_AFTER = '2026-10-03T03:05:30Z';
  const PROVIDER_RUN = run({ status: 'waiting_human', wait_reason: 'provider_backoff', wait_id: 'run-1:provider_backoff:1',
    wait_revision: 1, resume_after: RESUME_AFTER });

  afterEach(async () => { await changeLanguage('vi'); });

  it.each(['vi', 'en'] as const)('dòng trạng thái hiện đúng "API status: down" (%s); giờ thử lại là phần tử riêng', async (language) => {
    await changeLanguage(language);
    view({ history: [USER_MESSAGE], requests: [REQUEST], runs: { 'run-1': PROVIDER_RUN } });
    const summary = screen.getByTestId('activity-summary');
    expect(within(summary).getByTestId('provider-down')).toHaveTextContent('API status: down');
    const retry = within(summary).getByTestId('provider-retry-at');
    expect(retry).toHaveAttribute('dateTime', RESUME_AFTER);
    expect(retry.textContent).not.toContain('API status: down');
  });

  it('không phải chờ người: không có nút Tiếp tục; vẫn hủy và tạm dừng được', () => {
    const onCancelWaiting = vi.fn();
    const onPauseRequest = vi.fn();
    view({ history: [USER_MESSAGE], requests: [REQUEST], runs: { 'run-1': PROVIDER_RUN }, onCancelWaiting, onPauseRequest,
      onResumeRequest: vi.fn() });
    expect(screen.queryByRole('button', { name: 'Tiếp tục' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Hủy yêu cầu đang chờ' }));
    fireEvent.click(screen.getByRole('button', { name: 'Xác nhận hủy' }));
    expect(onCancelWaiting).toHaveBeenCalledWith(REQUEST);
  });

  it('run chờ người không hiện "API status: down"', () => {
    view({ history: [USER_MESSAGE], requests: [REQUEST], runs: { 'run-1': run({ status: 'waiting_human',
      wait_reason: 'input', wait_id: 'run-1:input:1', wait_revision: 1 }) } });
    expect(screen.queryByTestId('provider-down')).toBeNull();
  });
});

describe('Spec 054: dòng thời gian, câu tiến độ, câu trả lời đầy đủ, nhãn duyệt', () => {
  const at = (minute: number) => `2026-10-03T08:${String(minute).padStart(2, '0')}:00Z`;
  const ANSWER = '## Kết luận\n\nTỷ lệ sẵn sàng giảm **116/136 → 100/136** do trạm sạc lỗi.\n\n- Ca sáng: thiếu 16 xe';
  const REPORT = {
    observations: [{ statement: 'Số xe sẵn sàng 06:00 là 100/136', claim_type: 'metric' as const, source_refs: [] }],
    hypotheses: [{ statement: 'Trạm sạc khu vực A lỗi', basis: 'Nhật ký trạm', needs_verification: 'Xưởng kiểm tra' }],
    limitations: ['Chưa có dữ liệu ca đêm'],
  };
  const user = message({ message_id: 'msg-u1', sequence: 1, created_at: at(0) });
  const progress1 = message({ message_id: 'msg:run-1:progress:1', author_ref: AGENT, kind: 'progress', sequence: 2,
    run_id: 'run-1', created_at: at(1), text: 'Đang giao song song cho stock-analyst.' });
  const planMessage = message({ message_id: 'msg:run-1:proposal:run-1:plan:1', author_ref: AGENT, kind: 'approval',
    sequence: 3, run_id: 'run-1', created_at: at(2), text: 'sample-orchestrator đề xuất kế hoạch: Rà soát\n1. Đọc — stock-analyst',
    decision: { proposal_id: 'run-1:plan', proposal_revision: 1, choice: 'approve', actor_ref: MANAGER, decided_at: at(3) } });
  const progress2 = message({ message_id: 'msg:run-1:progress:3', author_ref: AGENT, kind: 'progress', sequence: 4,
    run_id: 'run-1', created_at: at(4), text: 'stock-analyst xong: số liệu giảm.' });
  const final = message({ message_id: 'msg:run-1:final', author_ref: AGENT, kind: 'result', sequence: 6, run_id: 'run-1',
    created_at: at(6), text: ANSWER, report: REPORT });
  // Tin của request thứ hai gửi giữa chừng (xếp hàng) — sequence nằm giữa các tin của request thứ nhất.
  const queuedUser = message({ message_id: 'msg-u2', text: 'Yeu cau thu hai', sequence: 5, request_id: 'req-2',
    created_at: at(5) });
  const PLAN_VIEW = {
    run_id: 'run-1', agent_ref: AGENT, plan_id: 'run-1:plan', status: 'approved', pending: null,
    approved: { revision: 1, title: 'Rà soát', scope: '', steps: [{ step_id: 's1', number: 1, title: 'Đọc', agent_ref:
      'stock-analyst', expected_output: '', status: 'done' }], assumptions: [], open_questions: [], edited: false,
      approval: 'human', diff: null },
    pending_decision: null, decisions: [], updated_at: at(3),
  };
  const done = run({ status: 'succeeded', has_plan: true });
  const REQUEST_2 = { ...REQUEST, request_id: 'req-2', run_id: null, status: 'queued', enqueue_sequence: 2 } as RequestView;
  const order = (...nodes: Element[]) => nodes.every((node, index) => index === 0
    || !!(nodes[index - 1].compareDocumentPosition(node) & Node.DOCUMENT_POSITION_FOLLOWING));

  it('mục G: mọi mục theo giờ của chính nó: tin giao việc < thẻ kế hoạch < tin 08:05 của request sau < câu trả lời 08:06 (dòng lượt gắn trên câu trả lời)', async () => {
    stubFetch((url) => (url.includes('/runs/run-1/plan') ? jsonResponse(PLAN_VIEW) : undefined));
    view({ history: [user, progress1, planMessage, progress2, queuedUser, final], requests: [REQUEST, REQUEST_2],
      runs: { 'run-1': done } });
    const card = await screen.findByRole('region', { name: 'Kế hoạch: Rà soát' });
    const answer = screen.getByRole('article', { name: 'Tin nhắn từ Điều phối mẫu' });
    // Spec 062 (D19): câu tiến độ của agent gốc đứng riêng tại lúc của nó (không gộp vào dòng lượt).
    const notes = screen.getAllByTestId('progress-note');
    expect(notes.map((note) => note.textContent)).toEqual([
      'Đang giao song song cho Phân tích mẫu.', 'Phân tích mẫu xong: số liệu giảm.']);
    expect(order(screen.getByText('Xin chao'), notes[0], card, notes[1], screen.getByText('Yeu cau thu hai'), answer))
      .toBe(true);
    // Đầu hàng của câu trả lời là giờ của chính câu trả lời (không phải lúc request bắt đầu).
    expect(within(answer).getByTestId('message-head').querySelector('time')).toHaveTextContent(formatClock(at(6)));
    // D21: lượt đã xong không có dòng lượt ("Chi tiết công việc", "Đã trả lời").
    expect(screen.queryByRole('region', { name: /^Hoạt động của / })).toBeNull();
    expect(screen.queryByText(/đã xử lý xong/)).toBeNull();
    expect(screen.queryByText(/đề xuất kế hoạch/)).toBeNull();
  });

  it('Spec 062 (D19) + sửa đổi 12/10/2026: các lời gọi liền nhau là một dòng nhóm thu gọn (đang chạy: việc mới nhất); mở ra mỗi lời gọi một dòng, bấm dòng xem tham số; câu tiến độ đứng riêng', async () => {
    const step = (n: number, status: 'ok' | 'running') => ({ step_id: `run-1:tool:${n}`, run_id: 'run-1', agent_ref: AGENT,
      kind: 'tool_call', status, step_no: n, tool_id: 'fleet.rows', activity_label: 'đọc bảng đội xe', outcome_kind: null,
      args_preview: '{"depot":"KV01","limit":50}', result_chars: status === 'ok' ? 1234 : null,
      duration_ms: status === 'ok' ? 1500 : null,
      reasoning_requested: false, reasoning_summary: null, started_at: at(1), finished_at: status === 'ok' ? at(2) : null });
    stubFetch((url) => (url.includes('/runs/run-1/activity') ? jsonResponse({ run_id: 'run-1', root_run_id: 'run-1',
      items: [step(1, 'ok'), step(2, 'ok'), step(3, 'running')] }) : undefined));
    const progress3 = message({ message_id: 'msg:run-1:progress:5', author_ref: AGENT, kind: 'progress', sequence: 5,
      run_id: 'run-1', created_at: at(5), text: 'Đã tìm thấy 3 xe hết đăng kiểm.' });
    view({ history: [user, progress1, progress2, progress3], requests: [REQUEST], runs: { 'run-1': run() } });
    // Thu gọn mặc định cả khi đang chạy: một dòng nhóm, vòng quay + việc mới nhất ở dạng tiếp diễn.
    const group = await screen.findByTestId('trace-group');
    const summary = within(group).getByTestId('trace-group-summary');
    expect(group).toHaveAttribute('data-status', 'running');
    expect(summary).toHaveAttribute('aria-expanded', 'false');
    expect(summary).toHaveTextContent(/^Đang đọc bảng đội xe…›$/);
    expect(screen.queryAllByTestId('trace-line')).toHaveLength(0);
    expect(document.body).not.toHaveTextContent(/fleet\.rows/);
    const notes = screen.getAllByTestId('progress-note');
    expect(notes.map((note) => note.textContent)).toEqual([
      'Đang giao song song cho Phân tích mẫu.', 'Phân tích mẫu xong: số liệu giảm.', 'Đã tìm thấy 3 xe hết đăng kiểm.']);
    // Theo giờ: câu 08:01 < nhóm việc (bắt đầu 08:01) < câu 08:04 < câu 08:05 < dòng "đang làm" cuối lượt.
    const live = screen.getByTestId('live-turn-inline');
    expect(order(notes[0], group, notes[1], notes[2], live)).toBe(true);
    // Mở nhóm: mỗi lời gọi một dòng (nhãn đọc được, không tên tool thô).
    fireEvent.click(summary);
    expect(summary).toHaveAttribute('aria-expanded', 'true');
    const lines = within(group).getAllByTestId('trace-line');
    expect(lines.map((line) => [line.getAttribute('data-status'), line.textContent])).toEqual([
      ['ok', 'Đọc bảng đội xe'], ['ok', 'Đọc bảng đội xe'], ['running', 'Đang đọc bảng đội xe…']]);
    expect(document.body).not.toHaveTextContent(/fleet\.rows/);
    // Bấm một dòng: chi tiết ngay dưới — công cụ, tham số, trạng thái, thời lượng, cỡ kết quả (không có nội dung kết quả).
    const first = lines[0].closest('button')!;
    expect(first).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(first);
    expect(first).toHaveAttribute('aria-expanded', 'true');
    const detail = within(group).getByTestId('trace-detail');
    expect(detail).toHaveTextContent('Công cụfleet.rows');
    expect(detail).toHaveTextContent('Trạng tháixong');
    expect(detail).toHaveTextContent(/Thời lượng1[,.]5 s/);
    expect(detail).toHaveTextContent('Kết quả1234 ký tự');
    expect(within(detail).getByTestId('trace-args').textContent).toBe('{\n  "depot": "KV01",\n  "limit": 50\n}');
    expect(detail).toHaveTextContent('Nội dung kết quả không được lưu');
    const turn = within(live).getByTestId('activity-summary');
    expect(turn).toHaveAttribute('data-tone', 'working');
    expect(turn).toHaveTextContent(/^Điều phối mẫuđang làm$/);
    expect(turn).not.toHaveAttribute('aria-expanded');
    expect(screen.queryByTestId('activity-note')).toBeNull();
    expect(screen.queryByTestId('answer-actions')).toBeNull();
  });

  it('Spec 062 (D19): dòng vết xong tại chỗ khi lời gọi xong — không dời xuống cuối, không thu gọn khi lượt kết thúc', async () => {
    const item = (status: 'ok' | 'running') => ({ step_id: 'run-1:tool:1', run_id: 'run-1', agent_ref: AGENT,
      kind: 'tool_call', status, step_no: 1, tool_id: 'skill_load', activity_label: 'đọc kỹ năng Lập kế hoạch',
      outcome_kind: null, reasoning_requested: false, reasoning_summary: null, started_at: at(1),
      finished_at: status === 'ok' ? at(2) : null });
    let current: 'ok' | 'running' = 'running';
    stubFetch((url) => (url.includes('/runs/run-1/activity') ? jsonResponse({ run_id: 'run-1', root_run_id: 'run-1',
      items: [item(current)] }) : undefined));
    const { update } = view({ history: [user], requests: [REQUEST], runs: { 'run-1': run() } });
    expect(await screen.findByTestId('trace-line')).toHaveTextContent('Đang đọc kỹ năng Lập kế hoạch…');
    current = 'ok';
    update({ history: [user, final], requests: [REQUEST], runs: { 'run-1': run({ status: 'succeeded', version: 2 }) } });
    await waitFor(() => expect(screen.getByTestId('trace-line')).toHaveTextContent(/^Đọc kỹ năng Lập kế hoạch$/));
    const answer = screen.getByRole('article', { name: 'Tin nhắn từ Điều phối mẫu' });
    expect(order(screen.getByText('Xin chao'), screen.getByTestId('trace-line'), answer)).toBe(true);
    expect(screen.queryByTestId('activity-summary')).toBeNull();
    // Sửa đổi 12/10/2026: nhóm chỉ một việc hiện thẳng dòng của việc đó (không có dòng nhóm).
    expect(screen.queryByTestId('trace-group')).toBeNull();
  });

  it('mục C + Spec 062 (D21): lượt xong không có "Chi tiết công việc" — việc đã làm là các dòng vết (không dấu ✓)', async () => {
    const item = (n: number) => ({ step_id: `run-1:tool:${n}`, run_id: 'run-1', agent_ref: AGENT, kind: 'tool_call',
      status: 'ok', step_no: n, tool_id: 'fleet.rows', outcome_kind: null, reasoning_requested: false,
      reasoning_summary: null, started_at: at(1), finished_at: at(2) });
    stubFetch((url) => (url.includes('/runs/run-1/activity') ? jsonResponse({ run_id: 'run-1', root_run_id: 'run-1',
      items: [item(1), item(2)] }) : undefined));
    view({ history: [user, progress1, final], requests: [{ ...REQUEST, status: 'finished' } as RequestView],
      runs: { 'run-1': run({ run_id: 'run-1', status: 'succeeded' }) } });
    // Sửa đổi 12/10/2026: hai việc liền nhau là một dòng nhóm bằng lời thường.
    const summary = await screen.findByTestId('trace-group-summary');
    expect(summary).toHaveTextContent(/^Đọc dữ liệu 2 lần›$/);
    fireEvent.click(summary);
    const lines = screen.getAllByTestId('trace-line');
    // Không có activity_label (dòng ghi trước Spec 054): nhãn theo loại việc.
    expect(lines.map((line) => line.textContent)).toEqual(['Đọc dữ liệu', 'Đọc dữ liệu']);
    expect(screen.queryByTestId('activity-summary')).toBeNull();
    expect(screen.queryByText(/Chi tiết công việc|đã xử lý xong|đã làm việc với/)).toBeNull();
  });

  it('Spec 062 (D22): bản sửa kế hoạch là mục mới sau những việc đã xảy ra — bản 1 giữ chỗ (nhãn "đã sửa ở bản 2"), con xong và câu lý do đứng giữa', async () => {
    const planStep = (step_id: string, title: string, extra: Record<string, unknown> = {}) => ({ step_id, number: 1, title,
      agent_ref: 'stock-analyst', expected_output: '', status: 'pending', attempts: 0, thread_ids: [], ...extra });
    const v1 = { revision: 1, title: 'Rà soát', scope: '', assumptions: [], open_questions: [], edited: false,
      approval: 'auto', diff: null, removed_steps: [], created_at: at(2),
      steps: [planStep('a', 'Đọc số liệu', { status: 'done', thread_ids: ['asg-a'] }), planStep('b', 'Đối chiếu ca')] };
    const v2 = { ...v1, revision: 2, created_at: at(5), steps: [v1.steps[0], planStep('c', 'Đối chiếu ca đêm')],
      removed_steps: [planStep('b', 'Đối chiếu ca')] };
    stubFetch((url) => (url.includes('/runs/run-1/plan') ? jsonResponse({ ...PLAN_VIEW, approved: v2, history: [v1] })
      : url.includes('/runs/run-1/activity') ? jsonResponse({ run_id: 'run-1', root_run_id: 'run-1', items: [
        { step_id: 'run-1:tool:0', run_id: 'run-1', agent_ref: AGENT, kind: 'tool_call', status: 'ok', step_no: 0,
          tool_id: 'skill_load', activity_label: 'đọc kỹ năng Lập kế hoạch', reasoning_requested: false,
          started_at: at(1), finished_at: at(1) }] }) : undefined));
    const done = { thread_id: 'asg-a', conversation_id: 'conv-1', parent_thread_id: null, depth: 0, root_run_id: 'run-1',
      request_id: 'req-1', parent_run_id: 'run-1', child_run_id: 'run-a', from_agent_ref: AGENT, to_agent_ref: 'stock-analyst',
      objective_preview: 'brief dài', status: 'done', wait_reason: null, message_count: 2, created_at: at(3),
      updated_at: at(4), with_state: 'done', with_ref: null, result_preview: null,
      plan_step: { step_id: 'a', number: 1, title: 'Đọc số liệu' } } as NonNullable<Props['threads']>[number];
    const reason = message({ message_id: 'msg:run-1:progress:4', author_ref: AGENT, kind: 'progress', sequence: 3,
      run_id: 'run-1', created_at: '2026-10-03T08:04:30Z', text: 'Mốc 06:00 là ranh giới ca, tôi sửa kế hoạch.' });
    const answer = { ...final, sequence: 4 };
    view({ history: [user, reason, answer], requests: [REQUEST], runs: { 'run-1': run({ status: 'succeeded',
      has_plan: true, child_refs: ['run-a'] }), 'run-a': run({ run_id: 'run-a', agent_ref: 'stock-analyst',
      status: 'succeeded' }) }, threads: [done], onOpenThread: vi.fn() });
    await waitFor(() => expect(screen.getAllByTestId('plan-card')).toHaveLength(2));
    const [first, second] = screen.getAllByTestId('plan-card');
    const skill = await screen.findByTestId('trace-line');
    expect(skill).toHaveTextContent(/^Đọc kỹ năng Lập kế hoạch$/);
    expect(within(first).getByTestId('plan-revised-in')).toHaveTextContent('đã sửa ở bản 2');
    expect(within(second).getByTestId('plan-head')).toHaveTextContent('Đã sửa kế hoạch (bản 2)');
    const result = screen.getByTestId('trace-result');
    expect(result).toHaveTextContent(/xong· Đọc số liệu$/);
    const note = screen.getByTestId('progress-note');
    const reply = screen.getByRole('article', { name: 'Tin nhắn từ Điều phối mẫu' });
    expect(order(screen.getByText('Xin chao'), skill, first, result, note, second, reply)).toBe(true);
    // Bước bị bỏ gạch ngang trong bản 1; bản 2 chỉ có thẻ bước mới (số 3); không có "Chi tiết công việc".
    expect(within(first).getAllByTestId('step-card').map((card) => card.getAttribute('data-status'))).toEqual(['done', 'removed']);
    expect(within(second).getAllByTestId('step-card').map((card) => card.textContent?.match(/^\d+/)?.[0])).toEqual(['3']);
    expect(screen.queryByTestId('activity-summary')).toBeNull();
    expect(document.body).not.toHaveTextContent('brief dài');
  });

  it('câu trả lời là summary markdown đầy đủ; observation/giả thuyết/giới hạn không hiện (mục chi tiết đang tắt)', () => {
    view({ history: [user, final], requests: [REQUEST], runs: { 'run-1': run({ status: 'succeeded' }) } });
    const answer = screen.getByRole('article', { name: 'Tin nhắn từ Điều phối mẫu' });
    expect(within(answer).getByRole('heading', { name: 'Kết luận' })).toBeInTheDocument();
    expect(answer).toHaveTextContent('Ca sáng: thiếu 16 xe');
    expect(answer).not.toHaveTextContent('Số xe sẵn sàng 06:00 là 100/136');
    expect(answer).not.toHaveTextContent('Chưa có dữ liệu ca đêm');
    expect(within(answer).queryByRole('button', { name: 'Chi tiết & nguồn' })).toBeNull();
  });

  it('tin chờ duyệt đổi nhãn ngay khi có quyết định (không cần tải lại); run đã chờ phiếu khác không làm tin cũ "Cần bạn duyệt"', () => {
    const waiting = run({ status: 'waiting_human', wait_reason: 'approval', wait_id: 'run-1:proposal', wait_revision: 1,
      proposal_id: 'run-1:proposal' });
    const pendingApproval = message({ message_id: 'msg:run-1:proposal:run-1:proposal:1', author_ref: AGENT,
      kind: 'approval', sequence: 2, run_id: 'run-1', text: 'Đề xuất giao xưởng kiểm tra trạm sạc.', report: REPORT });
    const { update } = view({ history: [user, pendingApproval], requests: [REQUEST], runs: { 'run-1': waiting } });
    const card = screen.getByTestId('ask-card');
    expect(card).toHaveAttribute('data-active', 'true');
    expect(card).toHaveTextContent('Cần bạn duyệt');
    expect(card).not.toHaveTextContent('Đang chờ bạn xem xét');
    expect(screen.getByTestId('asked-by')).toHaveTextContent('xin bạn duyệt');

    // Quyết định đến qua lần đọc lại history (SSE `approval.decided`) trong khi run vẫn còn `waiting_human`.
    const decided = { ...pendingApproval, decision: { proposal_id: 'run-1:proposal', proposal_revision: 1,
      choice: 'approve' as const, actor_ref: MANAGER, decided_at: at(3) } };
    update({ history: [user, decided], requests: [REQUEST], runs: { 'run-1': waiting } });
    expect(screen.getByTestId('ask-card')).toHaveAttribute('data-active', 'false');
    expect(screen.queryByText('Cần bạn duyệt')).toBeNull();
    // Spec 081: quyết định xuống dòng trạng thái cuối thẻ; run chưa xong nên kết quả là "Đang thực hiện".
    expect(screen.queryByTestId('asked-by')).toBeNull();
    expect(within(screen.getByTestId('ask-card')).getByTestId('effect-outcome'))
      .toHaveTextContent(/^●Đang thực hiện·bạn đã duyệt$/);

    // Run chờ phiếu revision 2: tin của revision 1 (chưa có quyết định trong history) không thành thẻ đang chờ.
    const revision2 = run({ status: 'waiting_human', wait_reason: 'approval', wait_id: 'run-1:proposal', wait_revision: 2,
      proposal_id: 'run-1:proposal', version: 3 });
    update({ history: [user, pendingApproval], requests: [REQUEST], runs: { 'run-1': revision2 } });
    expect(screen.getByTestId('ask-card')).toHaveAttribute('data-active', 'false');
  });

  it('tạm dừng rồi chỉ dẫn mới: khối hoạt động tách quanh chỉ dẫn của người dùng theo thứ tự thời gian', () => {
    const thread = (id: string, created: string, status: 'done' | 'working') => ({
      thread_id: id, conversation_id: 'conv-1', parent_thread_id: null, depth: 0, root_run_id: 'run-1', request_id: 'req-1',
      parent_run_id: 'run-1', child_run_id: `run-${id}`, from_agent_ref: AGENT, to_agent_ref: 'stock-analyst',
      objective_preview: `Viec ${id}`, status, wait_reason: null, message_count: 1, created_at: created, updated_at: created,
      with_state: status === 'done' ? 'done' as const : 'working' as const, with_ref: null, result_preview: null,
    });
    const guidance = message({ message_id: 'msg-g', text: 'Chi xem kho A thoi', sequence: 3, request_id: null,
      run_id: 'run-1', created_at: at(3) });
    const progress3 = message({ message_id: 'msg:run-1:progress:4', author_ref: AGENT, kind: 'progress', sequence: 4,
      run_id: 'run-1', created_at: at(4), text: 'Đang làm lại theo chỉ dẫn.' });
    view({ history: [user, progress1, guidance, progress3], requests: [REQUEST], runs: { 'run-1': run() },
      threads: [thread('a', at(1), 'done'), thread('b', at(4), 'working')], onOpenThread: vi.fn() });
    // Bản Slack tối giản: dòng lượt đứng riêng của đoạn đã kết thúc bỏ (lặp tin giao việc). Đoạn đang chạy đi theo cuối
    // lượt như Claude (07/10): sau việc giao mới nhất, không còn kẹt dưới chỉ dẫn. Mỗi việc là tin giao việc tại lúc giao.
    const blocks = screen.getAllByRole('region', { name: 'Hoạt động của Điều phối mẫu' });
    expect(blocks).toHaveLength(1);
    const [lineA, lineB] = screen.getAllByTestId('task-line');
    expect(lineA).toHaveTextContent('Viec a');
    expect(lineB).toHaveTextContent('Viec b');
    expect(order(screen.getByText('Xin chao'), lineA, screen.getByText('Chi xem kho A thoi'), lineB, blocks[0]))
      .toBe(true);
    expect(screen.getByText('Chi xem kho A thoi').closest('article')!.contains(blocks[0])).toBe(false);
    expect(screen.queryByText(/Đã giao 1 việc cho Phân tích mẫu/)).toBeNull();
  });
});

describe('ConversationView — cho ai (Spec 055 §3)', () => {
  const OTHER = 'user-sample-reviewer';
  const otherRequest = { ...REQUEST, request_id: 'req-2', requester_id: OTHER, run_id: 'run-2', enqueue_sequence: 2 } as RequestView;
  const mine = message({ message_id: 'msg-u1', text: 'Cau hoi cua toi', requester_ref: MANAGER });
  const theirs = message({ message_id: 'msg-u2', author_ref: OTHER, text: 'Cau hoi cua nguoi khac', sequence: 2,
    request_id: 'req-2', requester_ref: OTHER });
  const answerMine = message({ message_id: 'msg:run-1:final', author_ref: AGENT, kind: 'result', text: 'Tra loi cho toi',
    sequence: 3, run_id: 'run-1', requester_ref: MANAGER });

  // Spec 055 §6: chip/huy hiệu/lọc chỉ trong phòng (`kind = room`); hội thoại riêng ẩn.
  const roomConversation = { conversation_id: 'conv-1', target_agent_id: AGENT, created_at: '2026-09-25T00:00:00Z',
    title: null, version: 1, kind: 'room', room_id: 'phong-mau' } as Props['conversation'];

  // Phòng có màu thành viên (`color_index`): người quản lý = 2, người kia = 4 (màu người tránh màu agent — phản hồi #7).
  const ROOM = { room_id: 'phong-mau', name: 'Phòng mẫu', lead_agent_id: AGENT, agent_ids: ['stock-analyst'],
    conversation_id: 'conv-1', members: [
      { principal_id: MANAGER, display_name: 'Trưởng vận hành kho', color_index: 2, position: 'Quản lý kho' },
      { principal_id: OTHER, display_name: 'Người duyệt mẫu', color_index: 4, position: 'Duyệt' },
    ] } as unknown as Props['room'];
  const MANAGER_HUE = String(memberTone(2).hue);
  const OTHER_HUE = String(memberTone(4).hue);
  const answers = () => screen.queryAllByTestId('requester-answer');

  it('hội thoại riêng: không thanh màu, không bộ lọc', () => {
    view({ history: [mine, answerMine], requests: [REQUEST], runs: { 'run-1': run({ status: 'succeeded' }) } });
    expect(answers()).toHaveLength(0);
    expect(screen.queryByTestId('requester-rail')).toBeNull();
    expect(screen.queryByTestId('requester-filter')).toBeNull();
    expect(screen.getByText('Tra loi cho toi')).toBeInTheDocument();
  });

  it('phản hồi #20 (bản Slack tối giản): câu trả lời có dòng "trả lời @<Người>" theo màu người; không còn thanh màu bên trái', () => {
    stubFetch(() => undefined);
    view({ conversation: roomConversation, room: ROOM, history: [mine, theirs, answerMine],
      requests: [{ ...REQUEST, status: 'finished' } as RequestView, otherRequest],
      runs: { 'run-1': run({ status: 'succeeded' }), 'run-2': run({ run_id: 'run-2' }) } });
    expect(screen.queryByTestId('requester-rail')).toBeNull();
    expect(answers()).toHaveLength(1);
    const [answer] = answers();
    expect(answer).not.toHaveClass('answer-bar');
    expect(answer).toHaveAttribute('data-requester', MANAGER);
    const replyTo = within(answer).getByTestId('reply-to-requester');
    expect(replyTo).toHaveTextContent('trả lời @Trưởng vận hành kho');
    expect(within(replyTo).getByTestId('mention').style.getPropertyValue('--mention-hue')).toBe(MANAGER_HUE);
    expect(answer).toHaveTextContent('Tra loi cho toi');
    // Tin của người (không phải câu trả lời) không có thanh; avatar người theo màu thành viên.
    const theirRow = screen.getByRole('article', { name: `Tin nhắn từ ${OTHER}` });
    expect(within(theirRow).queryByTestId('requester-answer')).toBeNull();
    expect(within(theirRow).getByTestId('person-avatar').style.getPropertyValue('--person-hue')).toBe(OTHER_HUE);
    // Chấm màu trên avatar đầu hàng của agent đang làm cho người kia (request active). Mục G: câu trả lời đứng theo giờ
    // của nó, sau tin của người kia → có đầu hàng riêng.
    expect(screen.getAllByTestId('requester-badge')[0]).toHaveAttribute('title', OTHER);
    const agentRow = screen.getByRole('article', { name: 'Tin nhắn từ Điều phối mẫu' });
    expect(within(agentRow).getByTestId('message-head')).toBeInTheDocument();
  });

  it('phản hồi #19: "Lọc theo người" là popover có chấm màu thật của từng người và ẩn việc người khác', () => {
    stubFetch(() => undefined);
    view({ conversation: roomConversation, room: ROOM, history: [mine, theirs, answerMine],
      requests: [{ ...REQUEST, status: 'finished' } as RequestView, otherRequest],
      runs: { 'run-1': run({ status: 'succeeded' }), 'run-2': run({ run_id: 'run-2' }) } });
    const filter = screen.getByTestId('requester-filter');
    expect(filter.querySelector('select')).toBeNull();
    fireEvent.click(within(filter).getByRole('button', { name: /^Lọc\ theo\ người(: |$)/ }));
    const options = within(screen.getByRole('listbox')).getAllByRole('option');
    expect(options.map((option) => [option.textContent,
      option.querySelector('[data-testid="requester-swatch"]')?.getAttribute('data-hue') ?? null])).toEqual([
      ['Mọi người', null], ['Trưởng vận hành kho', MANAGER_HUE], [OTHER, OTHER_HUE]]);
    fireEvent.click(options[1]);
    expect(within(filter).getByTestId('requester-swatch')).toHaveAttribute('data-requester', MANAGER);
    expect(screen.getByText('Cau hoi cua toi')).toBeInTheDocument();
    expect(screen.queryByText('Cau hoi cua nguoi khac')).toBeNull();
    fireEvent.click(within(filter).getByRole('button', { name: /^Lọc\ theo\ người(: |$)/ }));
    fireEvent.click(within(screen.getByRole('listbox')).getByRole('option', { name: /Mọi người/ }));
    expect(screen.getByText('Cau hoi cua nguoi khac')).toBeInTheDocument();
  });

  it('@nhắc có màu từ `addressed_to`: agent theo màu avatar (nền nhạt), người theo màu thành viên', () => {
    stubFetch(() => undefined);
    const mentionAgent = { ...mine, text: '@Phân tích mẫu xem giúp số xe', addressed_to: ['agent:stock-analyst'] };
    const mentionPerson = { ...theirs, text: 'Nhờ @Trưởng vận hành kho xác nhận', addressed_to: [`user:${MANAGER}`] };
    view({ conversation: roomConversation, room: ROOM, history: [mentionAgent, mentionPerson],
      requests: [REQUEST, otherRequest], runs: { 'run-1': run(), 'run-2': run({ run_id: 'run-2' }) } });
    const mentions = screen.getAllByTestId('mention');
    expect(mentions.map((node) => [node.textContent, node.getAttribute('data-mention')])).toEqual([
      ['@Phân tích mẫu', 'agent:stock-analyst'], ['@Trưởng vận hành kho', `user:${MANAGER}`]]);
    expect(mentions[0]).toHaveClass('mention-agent');
    expect(mentions[0].style.getPropertyValue('--mention')).not.toBe('');
    // Tooltip là mô tả/vai trò, không phải id (phản hồi #14).
    expect(mentions[0]).toHaveAttribute('title', 'Phân tích');
    expect(mentions[1]).toHaveClass('mention-person');
    expect(mentions[1].style.getPropertyValue('--mention-hue')).toBe(MANAGER_HUE);
    // Chữ còn lại giữ nguyên.
    expect(screen.getByText(/xem giúp số xe/)).toBeInTheDocument();
  });

  it('agent hỏi một người trong phòng (`ask_member`): "@<Người>" theo màu của người đó thay nhãn "hỏi <Người>"', () => {
    stubFetch(() => undefined);
    const waiting = run({ run_id: 'run-2', status: 'waiting_human', wait_reason: 'input', wait_id: 'w', wait_revision: 1,
      wait_addressee: MANAGER });
    const question = message({ message_id: 'msg:run-2:wait:w:1', author_ref: AGENT, kind: 'question', sequence: 3,
      run_id: 'run-2', request_id: 'req-2', requester_ref: OTHER, addressed_to: [`user:${MANAGER}`],
      text: 'Xe TX0361 đã bàn giao chưa?' });
    view({ conversation: roomConversation, room: ROOM, history: [theirs, question], requests: [otherRequest],
      runs: { 'run-2': waiting } });
    const asked = screen.getByTestId('asked-by');
    const mention = within(asked).getByTestId('mention');
    expect(mention).toHaveTextContent('@Trưởng vận hành kho');
    expect(mention.style.getPropertyValue('--mention-hue')).toBe(MANAGER_HUE);
    expect(asked).not.toHaveTextContent('hỏi');
    expect(screen.getByTestId('ask-card')).toHaveTextContent('Cần bạn trả lời');
    // Người được hỏi không phải người giao việc nên không có thẻ việc: nút "Trả lời" vẫn ở tin hỏi (15/10).
    expect(screen.queryByTestId('pinned-tasks')).toBeNull();
    expect(within(screen.getByTestId('ask-card')).getByRole('button', { name: 'Trả lời' })).toBeInTheDocument();
    // Câu hỏi không phải câu trả lời: không có thanh màu.
    expect(answers()).toHaveLength(0);
  });

  it('phản hồi #15: menu "@" — agent chính đầu tiên, rồi agent khác, rồi người; bản tối giản 07/10: chỉ avatar · tên', () => {
    view({ conversation: roomConversation, room: ROOM, agentOptions: [
      { agent_id: 'stock-analyst', name: 'Phân tích mẫu', description: 'Phân tích số liệu kho' },
      { agent_id: AGENT, name: 'Điều phối mẫu', description: 'Điều phối công việc' },
    ], currentPersona: DEV_PERSONAS[OTHER] ?? { ...DEV_PERSONAS[MANAGER], id: OTHER } });
    const composer = screen.getByRole('combobox', { name: 'Nhắn #Phòng mẫu — gõ @ để giao việc cho agent' });
    fireEvent.change(composer, { target: { value: '@' } });
    const list = screen.getByRole('listbox', { name: 'Nhắc agent' });
    expect(within(list).getAllByRole('option').map((option) => option.getAttribute('data-ref'))).toEqual([
      `agent:${AGENT}`, 'agent:stock-analyst', `user:${MANAGER}`]);
    // Không dòng hướng dẫn, không tiêu đề nhóm "Agent"/"Người", không mô tả/vai trò, không nhãn "chính".
    expect(within(list).queryByText('Agent')).toBeNull();
    expect(within(list).queryByText('Người')).toBeNull();
    const lead = within(list).getAllByRole('option')[0];
    expect(lead).toHaveTextContent(/^Điều phối mẫu$/);
    expect(lead).not.toHaveTextContent(AGENT);
    const person = within(list).getAllByRole('option')[2];
    expect(person).toHaveTextContent('Trưởng vận hành kho');
    expect(person).not.toHaveTextContent('Quản lý kho');
    expect(screen.queryByText('Nhắc agent để giao việc, nhắc người để báo cho họ')).toBeNull();
  });

  it('F16: "@<tên ngắn>" gõ tay (từ đầu tên, chỉ một agent có) hoặc agent_id cũng là nhắc agent; từ đầu trùng thì không', () => {
    const onSendMessage = vi.fn();
    view({ conversation: roomConversation, room: ROOM, onSendMessage, agentOptions: [
      { agent_id: 'stock-analyst', name: 'S01 Phân tích mẫu', description: '' },
      { agent_id: AGENT, name: 'S02 Điều phối mẫu', description: '' },
    ], currentPersona: DEV_PERSONAS[OTHER] ?? { ...DEV_PERSONAS[MANAGER], id: OTHER } });
    const composer = screen.getByRole('combobox', { name: 'Nhắn #Phòng mẫu — gõ @ để giao việc cho agent' });
    fireEvent.change(composer, { target: { value: '@S02 xem giúp, cả @stock-analyst nữa' } });
    fireEvent.submit(composer.closest('form')!);
    expect(onSendMessage).toHaveBeenCalledWith('@S02 xem giúp, cả @stock-analyst nữa', [`agent:${AGENT}`, 'agent:stock-analyst']);
  });

  it('phản hồi #3: thẻ giao việc đã duyệt hiện "chờ <người> nhận" (đồng hồ tĩnh) · người duyệt; câu "Đã chuyển việc…" trùng thì ẩn', () => {
    stubFetch(() => undefined);
    const approval = message({ message_id: 'msg:run-1:proposal:run-1:proposal:1', author_ref: AGENT, kind: 'approval',
      sequence: 2, run_id: 'run-1', text: 'Giao xưởng hoàn tất bàn giao 4 xe', decision: { proposal_id: 'run-1:proposal',
        proposal_revision: 1, choice: 'approve', actor_ref: MANAGER, decided_at: '2026-09-25T00:01:00Z' } });
    const autoNote = message({ message_id: 'msg:run-1:auto_approval:1', author_ref: AGENT, kind: 'auto_approval', sequence: 3,
      run_id: 'run-1', text: 'Đã tự duyệt', auto_approval: { proposal_id: 'run-1:proposal', proposal_revision: 1,
        action: 'Giao việc → Người duyệt mẫu', reason: 'Đúng việc được nhờ' } });
    const ack = message({ message_id: 'msg:run-1:final', author_ref: AGENT, kind: 'result', sequence: 4, run_id: 'run-1',
      text: 'Đã chuyển việc và gửi thông báo cho người nhận.' });
    view({ conversation: roomConversation, room: ROOM, history: [mine, approval, autoNote, ack],
      requests: [{ ...REQUEST, status: 'finished' } as RequestView], runs: { 'run-1': run({ status: 'succeeded' }) },
      tasks: [task({ task_id: 't-1', source_run_id: 'run-1', assignee_ref: OTHER, status: 'open' })] });
    const card = screen.getByTestId('ask-card');
    const status = within(card).getByTestId('handoff-status');
    // Spec 081: một dòng "kết quả · quyết định" ở cuối thẻ; dòng trên không còn nhãn quyết định.
    expect(status).toHaveTextContent(new RegExp(`^Đã gửi cho ${OTHER} · chờ ${OTHER} nhận·bạn đã duyệt$`));
    expect(within(card).queryByTestId('asked-by')).toBeNull();
    expect(status.querySelector('svg')).not.toBeNull();
    expect(document.querySelector('.working-dot')).toBeNull();
    expect(screen.getByTestId('auto-approval-note')).toHaveTextContent(/^✓Tự duyệt theo quy tắc của bạn·Xem lý do$/);
    // Kết quả nằm trên thẻ phiếu; mục tự duyệt của cùng run không lặp lại.
    expect(within(screen.getByTestId('auto-approval-note')).queryByTestId('handoff-status')).toBeNull();
    expect(screen.queryByText('Đã chuyển việc và gửi thông báo cho người nhận.')).toBeNull();
  });

  it('phản hồi #3: run chỉ có mục tự duyệt (không có thẻ phiếu) → kết quả nằm trên chính mục tự duyệt', () => {
    stubFetch(() => undefined);
    const autoNote = message({ message_id: 'msg:run-1:auto_approval:1', author_ref: AGENT, kind: 'auto_approval', sequence: 2,
      run_id: 'run-1', text: 'Đã tự duyệt', auto_approval: { proposal_id: 'run-1:proposal', proposal_revision: 1,
        action: 'Ghi sheet', reason: 'Đúng việc được nhờ' } });
    const { unmount } = view({ conversation: roomConversation, room: ROOM, history: [mine, autoNote],
      requests: [{ ...REQUEST, status: 'finished' } as RequestView], runs: { 'run-1': run({ status: 'succeeded' }) } });
    // Spec 081: cùng kiểu dòng với người duyệt — kết quả · tự duyệt trên một dòng.
    expect(within(screen.getByTestId('auto-approval-note')).getByTestId('effect-outcome'))
      .toHaveTextContent(/^✓Đã thực hiện·tự duyệt theo quy tắc của bạn·Xem lý do$/);
    unmount();
    // Effect đã tự duyệt mà lỗi khi áp: không báo "Đã thực hiện" dù run xong.
    const failed = view({ conversation: roomConversation, room: ROOM, history: [mine, { ...autoNote,
      auto_approval: { ...autoNote.auto_approval!, effect_status: 'failed' } }],
      requests: [{ ...REQUEST, status: 'finished' } as RequestView], runs: { 'run-1': run({ status: 'succeeded' }) } });
    expect(within(screen.getByTestId('auto-approval-note')).getByTestId('effect-outcome'))
      .toHaveTextContent(/^✕Không thực hiện được·tự duyệt theo quy tắc của bạn·Xem lý do$/);
    failed.unmount();
    view({ conversation: roomConversation, room: ROOM, history: [mine, autoNote],
      requests: [{ ...REQUEST, status: 'finished' } as RequestView], runs: { 'run-1': run({ status: 'succeeded' }) },
      tasks: [task({ task_id: 't-2', source_run_id: 'run-1', assignee_ref: OTHER, status: 'in_progress' })] });
    expect(within(screen.getByTestId('auto-approval-note')).getByTestId('handoff-status'))
      .toHaveTextContent(new RegExp(`^●${OTHER} đã nhận việc·tự duyệt theo quy tắc của bạn·Xem lý do$`));
  });
});

describe('Spec 081: quyết định của phiếu ở dòng trạng thái cuối thẻ', () => {
  const OTHER = 'user-sample-reviewer';
  const CHILD = 'sample-analyst';
  const decision = (choice: 'approve' | 'reject' | 'revise', proposal = 'run-1:proposal') => ({ proposal_id: proposal,
    proposal_revision: 1, choice, actor_ref: MANAGER, decided_at: '2026-09-25T00:01:00Z' });
  const approval = (overrides: Partial<Message> = {}) => message({ message_id: 'msg:run-1:proposal:run-1:proposal:1',
    author_ref: AGENT, kind: 'approval', sequence: 2, run_id: 'run-1', text: 'Đề xuất ghi giá mới vào sheet.', ...overrides });
  const decided = (choice: 'approve' | 'reject' | 'revise', status: RunView['status'] = 'succeeded') => ({
    history: [USER_MESSAGE, approval({ decision: decision(choice) })], requests: [REQUEST],
    runs: { 'run-1': run({ status }) } });
  const card = () => screen.getByTestId('ask-card');
  afterEach(async () => { await changeLanguage('vi'); });

  it('phiếu đang chờ: không đổi — dòng trên "xin bạn duyệt", "Cần bạn duyệt", chưa có dòng trạng thái', () => {
    view({ history: [USER_MESSAGE, approval()], requests: [REQUEST], runs: { 'run-1': run({ status: 'waiting_human',
      wait_reason: 'approval', wait_id: 'run-1:proposal', wait_revision: 1, proposal_id: 'run-1:proposal' }) } });
    expect(card()).toHaveAttribute('data-active', 'true');
    expect(within(card()).getByTestId('asked-by')).toHaveTextContent(/^xin bạn duyệt$/);
    expect(card()).toHaveTextContent('Cần bạn duyệt');
    expect(within(card()).queryByTestId('decided-by')).toBeNull();
    expect(within(card()).queryByTestId('effect-outcome')).toBeNull();
    expect(within(card()).queryByTestId('decision-status')).toBeNull();
  });

  it('đã duyệt, run xong: đúng một dòng ở cuối thẻ "✓ Đã thực hiện · bạn đã duyệt"; dòng trên không còn quyết định', () => {
    view(decided('approve'));
    expect(within(card()).queryByTestId('asked-by')).toBeNull();
    expect(card()).not.toHaveTextContent('đã được bạn duyệt');
    const line = within(card()).getByTestId('effect-outcome');
    expect(line).toHaveAttribute('data-status', 'done');
    expect(line).toHaveTextContent(/^✓Đã thực hiện·bạn đã duyệt$/);
    expect(within(card()).getAllByTestId('decided-by')).toHaveLength(1);
    expect(within(card()).queryByTestId('decision-status')).toBeNull();
    // Dòng trạng thái là phần cuối của thẻ, sau nội dung đề xuất.
    expect(card().lastElementChild).toBe(line);
    expect(card()).toHaveTextContent(/^Đề xuất ghi giá mới vào sheet\.✓Đã thực hiện·bạn đã duyệt$/);
  });

  it('từ chối / yêu cầu sửa: dòng cuối ghi đúng quyết định, không có kết quả (kể cả khi run đã xong); duyệt mà run lỗi: chỉ quyết định', () => {
    const { update } = view(decided('reject'));
    const rejected = within(card()).getByTestId('decision-status');
    expect(rejected).toHaveAttribute('data-status', 'reject');
    expect(rejected).toHaveTextContent(/^✕Bạn đã từ chối$/);
    expect(card().lastElementChild).toBe(rejected);
    expect(within(card()).queryByTestId('effect-outcome')).toBeNull();
    expect(within(card()).queryByTestId('asked-by')).toBeNull();

    update(decided('revise', 'running'));
    const revised = within(card()).getByTestId('decision-status');
    expect(revised).toHaveAttribute('data-status', 'revise');
    expect(revised).toHaveTextContent(/^↺Bạn đã yêu cầu sửa$/);
    expect(within(card()).queryByTestId('effect-outcome')).toBeNull();

    // Đã duyệt nhưng run lỗi: không có kết quả, quyết định đứng đầu dòng.
    update(decided('approve', 'failed'));
    expect(within(card()).getByTestId('decision-status')).toHaveTextContent(/^✓Bạn đã duyệt$/);
    expect(within(card()).queryByTestId('effect-outcome')).toBeNull();
  });

  it('dòng kết quả theo trạng thái effect của phiếu, không theo run: effect lỗi khi áp → "✕ Không thực hiện được" dù run xong', () => {
    const withEffect = (effect_status: EffectStatus, status: RunView['status'] = 'succeeded') => ({
      history: [USER_MESSAGE, approval({ decision: { ...decision('approve'), effect_status } })], requests: [REQUEST],
      runs: { 'run-1': run({ status }) } });
    const { update } = view(withEffect('failed'));
    let line = within(card()).getByTestId('effect-outcome');
    expect(line).toHaveAttribute('data-status', 'failed');
    expect(line).toHaveTextContent(/^✕Không thực hiện được·bạn đã duyệt$/);
    expect(card()).not.toHaveTextContent('Đã thực hiện');

    // Effect đã xong rồi run mới lỗi: việc đã làm vẫn báo "Đã thực hiện".
    update(withEffect('succeeded', 'failed'));
    expect(within(card()).getByTestId('effect-outcome')).toHaveTextContent(/^✓Đã thực hiện·bạn đã duyệt$/);

    update(withEffect('waiting_access'));
    line = within(card()).getByTestId('effect-outcome');
    expect(line).toHaveAttribute('data-status', 'waiting_access');
    expect(line).toHaveTextContent(/Chờ cấp quyền·bạn đã duyệt$/);

    update(withEffect('unconfirmed'));
    expect(within(card()).getByTestId('effect-outcome')).toHaveTextContent(/^\?Chưa rõ kết quả·bạn đã duyệt$/);

    // Effect đang chạy, run chưa xong: "Đang thực hiện".
    update(withEffect('executing', 'running'));
    expect(within(card()).getByTestId('effect-outcome')).toHaveTextContent(/^●Đang thực hiện·bạn đã duyệt$/);
  });

  it('phòng: người A quyết định, người B xem → B thấy tên A ("✓ Đã thực hiện · <A> đã duyệt", "✕ <A> đã từ chối")', () => {
    const conversation = { conversation_id: 'conv-1', target_agent_id: AGENT, created_at: '2026-09-25T00:00:00Z',
      title: null, version: 1, kind: 'room', room_id: 'phong-mau' } as Props['conversation'];
    const room = { room_id: 'phong-mau', name: 'Phòng mẫu', lead_agent_id: AGENT, agent_ids: [], conversation_id: 'conv-1',
      members: [
        { principal_id: MANAGER, display_name: 'Trưởng vận hành kho', color_index: 2, position: 'Quản lý kho' },
        { principal_id: OTHER, display_name: 'Người duyệt mẫu', color_index: 4, position: 'Duyệt' },
      ] } as unknown as Props['room'];
    const viewer = DEV_PERSONAS[OTHER] ?? { ...DEV_PERSONAS[MANAGER], id: OTHER };
    const { update } = view({ ...decided('approve'), conversation, room, currentPersona: viewer });
    expect(within(card()).getByTestId('effect-outcome'))
      .toHaveTextContent(/^✓Đã thực hiện·Trưởng vận hành kho đã duyệt$/);
    expect(card()).not.toHaveTextContent('bạn');
    expect(within(card()).queryByTestId('asked-by')).toBeNull();

    update({ ...decided('reject'), conversation, room, currentPersona: viewer });
    expect(within(card()).getByTestId('decision-status')).toHaveTextContent(/^✕Trưởng vận hành kho đã từ chối$/);
  });

  it('phiếu của agent con đã duyệt, run chưa xong: dòng trên chỉ còn "Xem trao đổi"; dòng cuối "Đang thực hiện · bạn đã duyệt"', () => {
    stubFetch(() => undefined);
    const thread = {
      thread_id: 'asg-1', conversation_id: 'conv-1', parent_thread_id: null, depth: 0, root_run_id: 'run-1',
      request_id: 'req-1', parent_run_id: 'run-1', child_run_id: 'run-child', from_agent_ref: AGENT, to_agent_ref: CHILD,
      objective_preview: 'Ghi giá', status: 'working', wait_reason: null, message_count: 1,
      created_at: '2026-09-25T00:00:00Z', updated_at: '2026-09-25T00:01:00Z', with_state: 'working', with_ref: null,
      result_preview: null,
    } as const;
    const childApproval = approval({ message_id: 'msg:run-child:proposal:run-child:proposal:1', author_ref: CHILD,
      run_id: 'run-child', thread_id: 'asg-1', decision: decision('approve', 'run-child:proposal') });
    view({ history: [USER_MESSAGE, childApproval], requests: [REQUEST], threads: [thread], onOpenThread: vi.fn(),
      runs: { 'run-1': run({ status: 'waiting_children', child_refs: ['run-child'] }),
        'run-child': run({ run_id: 'run-child', agent_ref: CHILD, status: 'running' }) } });
    const top = within(card()).getByTestId('asked-by');
    expect(top).toHaveTextContent(/^Xem trao đổi$/);
    expect(within(top).getByRole('button', { name: 'Xem trao đổi' })).toBeInTheDocument();
    const line = within(card()).getByTestId('effect-outcome');
    expect(line).toHaveAttribute('data-status', 'running');
    expect(line).toHaveTextContent(/^●Đang thực hiện·bạn đã duyệt$/);
  });

  it('tiếng Anh: "✓ Done · approved by you", "✕ Rejected by you", "↺ Changes requested by you"', async () => {
    await changeLanguage('en');
    const { update } = view(decided('approve'));
    expect(within(card()).getByTestId('effect-outcome')).toHaveTextContent(/^✓Done·approved by you$/);
    update(decided('approve', 'running'));
    expect(within(card()).getByTestId('effect-outcome')).toHaveTextContent(/^●In progress·approved by you$/);
    update(decided('reject'));
    expect(within(card()).getByTestId('decision-status')).toHaveTextContent(/^✕Rejected by you$/);
    update(decided('revise'));
    expect(within(card()).getByTestId('decision-status')).toHaveTextContent(/^↺Changes requested by you$/);
  });
});

describe('ConversationView — chip chế độ duyệt (Spec 054 §1)', () => {
  it('khung soạn có chip chế độ duyệt cạnh nút gửi; ngoài provider mặc định là Tự động', () => {
    view({});
    const chip = screen.getByTestId('approval-mode-chip');
    expect(chip).toHaveTextContent('Tự động');
    expect(chip).toHaveAccessibleName(/Chế độ duyệt: Tự động/);
  });
});

describe('ConversationView — phòng vòng 2 (mục B, D, E, F, G)', () => {
  const OTHER = 'user-sample-reviewer';
  const CHILD = 'stock-analyst';
  const clock = (hour: number, minute: number, second = 0) =>
    new Date(Date.UTC(2026, 9, 4, hour, minute, second)).toISOString();
  const roomConversation = { conversation_id: 'conv-1', target_agent_id: AGENT, created_at: clock(7, 0), title: null,
    version: 1, kind: 'room', room_id: 'phong-mau' } as Props['conversation'];
  const ROOM = { room_id: 'phong-mau', name: 'Phòng mẫu', lead_agent_id: AGENT, agent_ids: [CHILD], conversation_id: 'conv-1',
    members: [
      { principal_id: MANAGER, display_name: 'Trưởng vận hành kho', color_index: 2, position: 'Quản lý kho' },
      { principal_id: OTHER, display_name: 'Người duyệt mẫu', color_index: 4, position: 'Duyệt' },
    ] } as unknown as Props['room'];
  const thread = {
    thread_id: 'asg-1', conversation_id: 'conv-1', parent_thread_id: null, depth: 0, root_run_id: 'run-1',
    request_id: 'req-1', parent_run_id: 'run-1', child_run_id: 'run-a', from_agent_ref: AGENT, to_agent_ref: CHILD,
    objective_preview: 'Tinh trang xe ca sang', status: 'done', wait_reason: null, message_count: 2, created_at: clock(7, 30),
    updated_at: clock(7, 33), with_state: 'done', with_ref: null, result_preview: 'Xe on dinh.', requester_ref: MANAGER,
  } as const;
  const question = message({ message_id: 'msg-qx', text: 'Ca sang nay the nao?', created_at: clock(7, 29), sequence: 1 });
  const delegation = message({ message_id: 'msg:run-1:delegation:asg-1', author_ref: AGENT, kind: 'delegation',
    sequence: 2, run_id: 'run-1', thread_id: 'asg-1', addressed_to: [`agent:${CHILD}`], text: 'Tinh trang xe ca sang',
    created_at: clock(7, 30) });
  const otherTalk = message({ message_id: 'msg-tt', author_ref: OTHER, text: 'Toi dang o xuong', sequence: 3,
    request_id: null, created_at: clock(7, 30, 30) });
  const childResult = message({ message_id: 'msg:run-a:final', author_ref: CHILD, kind: 'result', sequence: 4,
    run_id: 'run-a', thread_id: 'asg-1', addressed_to: [`agent:${AGENT}`], text: 'Xe on dinh. Chi tiet dai.',
    created_at: clock(7, 33) });
  const answer = message({ message_id: 'msg:run-1:final', author_ref: AGENT, kind: 'result', sequence: 5, run_id: 'run-1',
    text: 'Ca sang on dinh.', created_at: clock(7, 34) });
  const RUNS = { 'run-1': run({ status: 'succeeded', child_refs: ['run-a'] }),
    'run-a': run({ run_id: 'run-a', agent_ref: CHILD, status: 'succeeded' }) };
  const follows = (first: Element, second: Element) =>
    !!(first.compareDocumentPosition(second) & Node.DOCUMENT_POSITION_FOLLOWING);

  it('G: luồng theo giờ của từng mục — tin 07:30 của người khác đứng trên câu trả lời 07:34; đầu hàng là giờ của tin', () => {
    stubFetch(() => undefined);
    window.localStorage.removeItem(`cai.chat.seen.${MANAGER}.conv-1`);
    view({ conversation: roomConversation, room: ROOM, history: [question, delegation, otherTalk, childResult, answer],
      requests: [{ ...REQUEST, status: 'finished' } as RequestView], runs: RUNS, threads: [thread], onOpenThread: vi.fn() });
    const answerRow = screen.getByRole('article', { name: 'Tin nhắn từ Điều phối mẫu' });
    // Spec 062 (D19): con xong 07:33 là một dòng vết của A01 giữa tin 07:30 của người khác và câu trả lời 07:34.
    const result = screen.getByTestId('trace-result');
    const nodes = [screen.getByText('Ca sang nay the nao?'), screen.getByTestId('task-line'), screen.getByText('Toi dang o xuong'),
      result, answerRow];
    expect(nodes.every((node, index) => index === 0 || follows(nodes[index - 1], node))).toBe(true);
    // Dòng vết 07:33 mở hàng của A01 (đầu hàng là giờ của nó); câu trả lời 07:34 nối cùng hàng.
    const resultRow = result.closest('.msg-row') as HTMLElement;
    expect(within(resultRow).getByTestId('message-head').querySelector('time')).toHaveTextContent(formatClock(clock(7, 33)));
    // Bản Slack tối giản: không còn dòng "Báo cáo xong" (mục F) — trạng thái của con ở hàng trả lời.
    expect(screen.queryByTestId('child-event')).toBeNull();
    // D: thẻ việc là hàng tin của A01 (đầu hàng 07:30); trạng thái của con chỉ ở dòng vết 07:33.
    const delegationRow = screen.getByTestId('task-line').closest('.msg-row') as HTMLElement;
    expect(within(delegationRow).getByTestId('message-head')).toHaveTextContent(formatClock(clock(7, 30)));
    // Trả lời @người + trích một dòng câu hỏi; bấm → cuộn tới và nháy câu hỏi.
    const quote = within(answerRow).getByTestId('reply-quote');
    expect(quote).toHaveTextContent('“Ca sang nay the nao?”');
    fireEvent.click(quote);
    expect(document.getElementById('message-msg-qx')).toHaveClass('msg-flash');
  });

  it('B: lượt trò chuyện xong ("cảm ơn") chỉ còn tin của agent — không dòng lượt, không ở dải "đang làm"', async () => {
    const stub = stubFetch((url) => (url.includes('/runs/run-1/activity') ? jsonResponse({ run_id: 'run-1', root_run_id: 'run-1',
      items: [{ step_id: 'run-1:step:1', run_id: 'run-1', agent_ref: AGENT, kind: 'model_step', status: 'ok', step_no: 1,
        outcome_kind: 'final', reasoning_requested: false, reasoning_summary: null, started_at: clock(7, 40),
        finished_at: clock(7, 40, 5) }] }) : undefined));
    const thanks = message({ message_id: 'msg-thanks', text: '@Điều phối mẫu cảm ơn', created_at: clock(7, 40) });
    const reply = message({ message_id: 'msg:run-1:final', author_ref: AGENT, kind: 'result', sequence: 2, run_id: 'run-1',
      text: 'Không có gì!', created_at: clock(7, 40, 5) });
    view({ conversation: roomConversation, room: ROOM, history: [thanks, reply],
      requests: [{ ...REQUEST, status: 'finished' } as RequestView], runs: { 'run-1': run({ status: 'succeeded' }) } });
    await waitFor(() => expect(stub.callsTo('/runs/run-1/activity')).toHaveLength(1));
    expect(screen.getByText('Không có gì!')).toBeInTheDocument();
    // Lượt chỉ có lượt model (không tool): không có dòng vết.
    expect(screen.queryByTestId('trace-line')).toBeNull();
    expect(screen.queryByTestId('turn-line')).toBeNull();
    expect(screen.queryByRole('region', { name: 'Việc đang làm' })).toBeNull();
  });

  it('Spec 137 (AP-4): lời gọi tool của agent con cần tài khoản riêng → thẻ Kết nối dưới câu trả lời, chỉ người yêu cầu thấy; "Làm tiếp" gửi agent', async () => {
    let linked = false;
    stubFetch((url, init) => {
      if (url.includes('/runs/run-1/activity')) return jsonResponse({ run_id: 'run-1', root_run_id: 'run-1', items: [
        { step_id: 'run-c:tool:1', run_id: 'run-c', agent_ref: 'kb-researcher', kind: 'tool_call', status: 'error', step_no: 1,
          tool_id: 'drive_search', activity_label: 'tìm file Drive', outcome_kind: null, reasoning_requested: false,
          reasoning_summary: null, started_at: clock(7, 40, 1), finished_at: clock(7, 40, 2),
          connection_needed: { connector_id: 'google-personal', connector_name: 'Google Drive của bạn', account: 'user',
            reason: 'not_connected' } }] });
      if (url.endsWith('/connectors/my/google-personal/accounts')) return jsonResponse({ connector_id: 'google-personal',
        accounts: linked ? [{ account_id: null, label: 'me@example.test', default: true, status: 'connected', health: 'ok',
          legacy: true }] : [], health: linked ? 'ok' : null });
      if (url.endsWith('/connectors/my/google-personal/account-link') && init?.method === 'POST') {
        return jsonResponse({ connector_id: 'google-personal', authorization_url: 'https://accounts.example.test/o' });
      }
      return undefined;
    });
    vi.spyOn(window, 'open').mockReturnValue({ closed: false } as Window);
    const ask = message({ message_id: 'msg-ask', text: 'Tìm báo cáo tuần trong Drive của tôi', created_at: clock(7, 40) });
    const reply = message({ message_id: 'msg:run-1:final', author_ref: AGENT, kind: 'result', sequence: 2, run_id: 'run-1',
      text: 'Bạn cần kết nối Google Drive trước.', created_at: clock(7, 40, 5) });
    const onSendMessage = vi.fn();
    const initial = { history: [ask, reply], requests: [{ ...REQUEST, status: 'finished' } as RequestView],
      runs: { 'run-1': run({ status: 'succeeded' }) }, onSendMessage };
    const { update } = view(initial);
    const card = await screen.findByRole('region', { name: 'Cần kết nối Google Drive của bạn để làm tiếp' });
    expect(follows(screen.getByText('Bạn cần kết nối Google Drive trước.'), card)).toBe(true);
    fireEvent.click(within(card).getByRole('button', { name: 'Kết nối' }));
    await within(card).findByText('Đang chờ bạn đăng nhập ở cửa sổ mới…');
    linked = true;
    act(() => {
      window.dispatchEvent(new MessageEvent('message', { origin: window.location.origin,
        data: { type: 'cai:oauth-return', connector: 'google-personal', result: 'connected', reason: null } }));
    });
    fireEvent.click(await screen.findByRole('button', { name: 'Làm tiếp' }));
    expect(onSendMessage).toHaveBeenCalledWith('Mình đã kết nối Google Drive của bạn, làm tiếp việc vừa rồi nhé.',
      [`agent:${AGENT}`]);
    // Người khác xem cùng hội thoại không thấy thẻ tài khoản riêng của người yêu cầu.
    update({ ...initial, currentPersona: DEV_PERSONAS['user-sample-reviewer-1'] });
    await waitFor(() => expect(screen.queryByTestId('connect-card')).toBeNull());
  });

  it('G: dải "đang làm" — mỗi lượt đang chạy một dòng, tối đa 3 + "và N việc khác"', () => {
    stubFetch(() => undefined);
    const requests = [1, 2, 3, 4].map((n) => ({ ...REQUEST, request_id: `req-${n}`, run_id: `run-${n}`, enqueue_sequence: n,
      requester_id: n % 2 ? MANAGER : OTHER }) as RequestView);
    const runs = Object.fromEntries([1, 2, 3, 4].map((n) => [`run-${n}`, run({ run_id: `run-${n}` })]));
    view({ conversation: roomConversation, room: ROOM, history: [], requests, runs, polling: true });
    const strip = screen.getByRole('region', { name: 'Việc đang làm' });
    expect(within(strip).getAllByTestId('live-turn')).toHaveLength(3);
    expect(within(strip).getAllByTestId('live-turn')[1]).toHaveTextContent(new RegExp(`^Điều phối mẫuđang làm cho ${OTHER}·Đang xem yêu cầu…$`));
    fireEvent.click(within(strip).getByRole('button', { name: 'và 1 việc khác' }));
    expect(within(strip).getAllByTestId('live-turn')).toHaveLength(4);
    // Dải nằm ngay trên khung soạn.
    expect(follows(strip, screen.getByRole('combobox'))).toBe(true);
  });

  it('E + sửa đổi 12/10/2026: khung luồng cùng kiểu luồng chính — việc liền nhau là một dòng nhóm, câu tiến độ là chữ thường; bấm dòng chạy code thấy code + output', async () => {
    const at = (second: number) => new Date(Date.UTC(2026, 9, 4, 7, 31, second)).toISOString();
    const step = (id: string, kind: string, second: number, extra: Record<string, unknown> = {}) => ({ step_id: id,
      run_id: 'run-a', agent_ref: CHILD, kind, status: 'ok', step_no: 1, outcome_kind: null, reasoning_requested: false,
      reasoning_summary: null, started_at: at(second), finished_at: at(second + 1), ...extra });
    const item = (id: string, kind: string, author: string, text: string, second: number) => ({ item_id: id, kind,
      author_ref: author, text, created_at: at(second), message_id: null, source_refs: [], attachments: [],
      in_main_conversation: false, to_agent_ref: null, sub_thread_id: null, task_id: null, failure_code: null });
    const stub = stubFetch((url) => {
      if (url.includes('/threads/asg-1')) return jsonResponse({ ...thread, objective: 'Tinh trang xe ca sang', items: [
        item('p1', 'progress', CHILD, 'Doc bang trang thai', 1),
        item('g1', 'guidance', MANAGER, 'Chi xem KV01', 10),
        item('r1', 'result', CHILD, 'Xe on dinh.', 30),
      ] });
      if (url.includes('/runs/run-1/activity')) return jsonResponse({ run_id: 'run-1', root_run_id: 'run-1', items: [
        step('t1', 'tool_call', 2, { tool_id: 'fleet_db.vehicle_status_asof', activity_label: 'vehicle_status_asof · 200000' }),
        step('t2', 'tool_call', 3, { tool_id: 'fleet_db.vehicle_status_asof' }),
        step('s1', 'sandbox_exec', 4, { call_id: 'ci_1' }),
        step('t3', 'tool_call', 12, { tool_id: 'knowledge_search' }),
        step('s2', 'sandbox_exec', 13, { call_id: 'ci_2' }),
      ] });
      if (url.includes('/runs/run-a/sandbox-executions')) return jsonResponse({ run_id: 'run-a', items: ['ci_1', 'ci_2'].map((id) => ({
        call_id: id, source_id: `sandbox:${id}`, agent_ref: CHILD, status: 'completed', code: `print('${id}')`,
        outputs: [{ type: 'logs', logs: `out ${id}` }], files: [], produced_files: [], duration_ms: 500, created_at: at(4),
        withheld: false })) });
      return undefined;
    });
    const runs = { ...RUNS, 'run-a': run({ run_id: 'run-a', agent_ref: CHILD, status: 'succeeded', has_sandbox: true }) };
    view({ history: [question, delegation, childResult, answer], requests: [{ ...REQUEST, status: 'finished' } as RequestView],
      runs, threads: [thread], onOpenThread: vi.fn() });
    fireEvent.click(within(screen.getByTestId('task-line')).getByTestId('step-card'));
    const panel = screen.getByRole('complementary', { name: 'Việc của agent' });
    const groups = await within(panel).findAllByTestId('trace-group');
    expect(groups).toHaveLength(2);
    // Câu tiến độ của con là chữ thường (không "⎿"), đứng trước nhóm 1 và ngắt nhóm.
    const note = within(panel).getByText('Doc bang trang thai');
    expect(note).toHaveAttribute('data-kind', 'progress');
    expect(follows(note, groups[0])).toBe(true);
    // Nhóm 1: 2 lần đọc dữ liệu + 1 lần chạy code → một dòng bằng lời, thu gọn; không chi tiết máy.
    const summary = within(groups[0]).getByTestId('trace-group-summary');
    expect(summary).toHaveTextContent(/^Đọc dữ liệu 2 lần · chạy phép tính 1 lần›$/);
    expect(summary).toHaveAttribute('aria-expanded', 'false');
    expect(groups[0]).not.toHaveTextContent(/vehicle_status_asof|200000|ci_1/);
    // Tin thật (điều hướng) ngắt nhóm; nhóm 2 sau điều hướng.
    expect(follows(groups[0], within(panel).getByText('Chi xem KV01'))).toBe(true);
    expect(follows(within(panel).getByText('Chi xem KV01'), groups[1])).toBe(true);
    expect(within(groups[1]).getByTestId('trace-group-summary')).toHaveTextContent('Tra 1 tài liệu · chạy phép tính 1 lần');
    // Mở nhóm 1: mỗi việc một dòng theo thứ tự (nhãn đọc được).
    fireEvent.click(summary);
    const lines = within(groups[0]).getAllByTestId('trace-line');
    expect(lines.map((line) => line.textContent)).toEqual(['Vehicle_status_asof · 200000', 'Đọc dữ liệu', 'Chạy code']);
    // Bấm dòng chạy code: code + output của đúng lần chạy đó (API sandbox của run con).
    fireEvent.click(lines[2].closest('button')!);
    const detail = within(groups[0]).getByTestId('trace-detail');
    expect(await within(detail).findByTestId('sandbox-code')).toHaveTextContent("print('ci_1')");
    expect(within(detail).getByTestId('sandbox-output')).toHaveTextContent('out ci_1');
    expect(detail).not.toHaveTextContent('ci_2');
    expect(stub.callsTo('/runs/run-a/sandbox-executions').length).toBeGreaterThanOrEqual(1);
    // Code xem ở dòng của lần chạy; không còn thẻ code chung ở cuối luồng.
    expect(within(panel).queryByRole('region', { name: /Chạy code trong sandbox/ })).toBeNull();
  });
});

describe('Spec 062 §5–6: #n, thẻ việc ghim, phòng không tự trả lời', () => {
  const composer = () => screen.getByRole('combobox');
  const send = (text: string) => {
    fireEvent.change(composer(), { target: { value: text } });
    fireEvent.click(screen.getByRole('button', { name: /^(Gửi|Trả lời agent)$/ }));
  };
  const numbered = (number: number, extra: Partial<RequestView> = {}) => ({
    ...REQUEST, request_id: `req-${number}`, run_id: `run-${number}`, enqueue_sequence: number, task_number: number,
    ...extra } as RequestView);
  const opening = (number: number, text: string) => message({ message_id: `msg-${number}`, request_id: `req-${number}`,
    sequence: number, text });
  const asking = (number: number) => run({ run_id: `run-${number}`, status: 'waiting_human', wait_reason: 'input',
    wait_id: `run-${number}:input:1`, wait_revision: 1 });

  it('"#n <chữ>" vào việc của mình đang hỏi mình → câu trả lời đúng run; đang chạy → điều hướng; không tạo tin mới', () => {
    const onReply = vi.fn();
    const onSteerRun = vi.fn();
    const onSendMessage = vi.fn();
    const requests = [numbered(1), numbered(2)];
    const runs = { 'run-1': run({ run_id: 'run-1' }), 'run-2': asking(2) };
    view({ history: [opening(1, 'Lập lịch ca sáng'), opening(2, 'Xem trạm sạc')], requests, runs, onReply, onSteerRun,
      onSendMessage });
    send('#2 ưu tiên ca sáng');
    expect(onReply).toHaveBeenCalledWith(runs['run-2'], 'ưu tiên ca sáng');
    send('#1 chỉ xét KV01');
    expect(onSteerRun).toHaveBeenCalledWith(requests[0], runs['run-1'], 'chỉ xét KV01');
    expect(onSendMessage).not.toHaveBeenCalled();
  });

  it('"#n" của người khác hoặc việc đã xong → tin thường, kèm dòng mờ dưới tin', () => {
    const onSendMessage = vi.fn();
    const onSteerRun = vi.fn();
    const other = numbered(3, { requester_id: 'user-khac' });
    const done = numbered(4, { status: 'finished' });
    const sent = message({ message_id: 'msg-sent', request_id: 'req-9', sequence: 9, text: '#3 làm giúp' });
    const sentDone = message({ message_id: 'msg-sent-2', request_id: 'req-10', sequence: 10, text: '#4 thêm' });
    view({ history: [sent, sentDone], requests: [other, done], runs: { 'run-3': run({ run_id: 'run-3' }),
      'run-4': run({ run_id: 'run-4', status: 'succeeded' }) }, onSendMessage, onSteerRun });
    send('#3 làm giúp');
    expect(onSendMessage).toHaveBeenCalledWith('#3 làm giúp');
    expect(onSteerRun).not.toHaveBeenCalled();
    const notes = screen.getAllByTestId('hash-note').map((item) => item.textContent);
    expect(notes).toEqual(['#3 không phải việc của bạn — đã gửi như tin thường',
      '#4 không còn chạy — đã gửi như tin thường']);
  });

  it('thẻ ghim: một thẻ mỗi việc có số của mình (❓ khi đang hỏi mình); bấm thẻ chèn "#n " vào khung soạn', () => {
    const requests = [numbered(1), numbered(2), numbered(5, { requester_id: 'user-khac' }),
      numbered(6, { status: 'queued', run_id: null })];
    view({ history: [opening(1, '@sample-orchestrator Lập lịch ca sáng'), opening(2, 'Xem trạm sạc')], requests,
      runs: { 'run-1': run({ run_id: 'run-1' }), 'run-2': asking(2) } });
    const cards = within(screen.getByRole('region', { name: 'Việc đang chạy của bạn' })).getAllByTestId('pinned-task');
    expect(cards.map((card) => card.getAttribute('data-number'))).toEqual(['1', '2', '6']);
    expect(cards[0]).toHaveTextContent('Lập lịch ca sáng');
    expect(cards[0]).not.toHaveTextContent('@sample-orchestrator');
    expect(within(cards[1]).getByTestId('pinned-task-status')).toHaveTextContent('Chờ bạn trả lời');
    expect(within(cards[2]).getByTestId('pinned-task-status')).toHaveTextContent('Đang xếp hàng');
    fireEvent.click(within(cards[1]).getByRole('button', { name: /^Việc #2:/ }));
    expect(composer()).toHaveValue('#2 ');
    // Gõ "#" mở danh sách việc đang chạy của mình.
    fireEvent.change(composer(), { target: { value: '#' } });
    fireEvent.click(within(screen.getByTestId('hash-task-menu')).getAllByRole('option')[0]);
    expect(composer()).toHaveValue('#1 ');
  });

  it('thẻ gộp việc cần bạn làm: trả lời (câu hỏi ở dòng phụ, bấm để thoát/vào lại), xem & duyệt, tiếp tục khi tạm dừng', () => {
    const onOpenApproval = vi.fn();
    const onResumeRequest = vi.fn();
    const question = message({ message_id: 'msg:run-2:wait:1', author_ref: AGENT, kind: 'question', run_id: 'run-2',
      request_id: 'req-2', sequence: 5, text: 'Ca nào?' });
    const paused = numbered(4, { pause_state: 'paused' });
    view({ history: [opening(2, 'Xem trạm sạc'), opening(3, 'Giao xưởng'), opening(4, 'Kiểm tra xe chờ sạc'), question],
      requests: [numbered(2), numbered(3), paused], onOpenApproval, onResumeRequest, onPauseRequest: vi.fn(),
      runs: { 'run-2': asking(2), 'run-3': run({ run_id: 'run-3', status: 'waiting_human', wait_reason: 'approval',
        proposal_id: 'prop-3' }), 'run-4': run({ run_id: 'run-4', status: 'waiting_human', wait_reason: 'paused' }) } });
    const card = (number: number) => screen.getAllByTestId('pinned-task')
      .find((item) => item.getAttribute('data-number') === String(number))!;

    // Chat riêng: câu hỏi cũ nhất tự thành câu trả lời — thẻ ghi "Đang trả lời", bấm để thoát rồi "Trả lời" để vào lại.
    expect(within(card(2)).getByTestId('pinned-task-detail')).toHaveTextContent('Điều phối mẫu hỏi: “Ca nào?”');
    fireEvent.click(within(card(2)).getByRole('button', { name: 'Đang trả lời' }));
    fireEvent.click(within(card(2)).getByRole('button', { name: 'Trả lời' }));
    expect(within(card(2)).getByRole('button', { name: 'Đang trả lời' })).toHaveAttribute('aria-pressed', 'true');

    fireEvent.click(within(card(3)).getByRole('button', { name: 'Xem & duyệt' }));
    expect(onOpenApproval).toHaveBeenCalledWith('prop-3');

    // Việc tạm dừng có thẻ: thẻ có Tiếp tục và gợi ý chỉ dẫn, không còn thanh "Đã tạm dừng" riêng.
    expect(within(card(4)).getByTestId('pinned-task-detail')).toHaveTextContent('Nhập chỉ dẫn');
    expect(screen.queryByText(/^Đã tạm dừng\./)).toBeNull();
    fireEvent.click(within(card(4)).getByRole('button', { name: 'Tiếp tục' }));
    expect(onResumeRequest).toHaveBeenCalledWith(paused);
  });

  it('15/10: việc của mình đang hỏi mình — nút "Trả lời" chỉ ở thẻ việc trên khung soạn, không lặp ở tin hỏi', () => {
    const question = message({ message_id: 'msg:run-2:wait:run-2:input:1:1', author_ref: AGENT, kind: 'question',
      run_id: 'run-2', request_id: 'req-2', sequence: 5, text: 'Ca nào?' });
    view({ history: [opening(2, 'Xem trạm sạc'), question], requests: [numbered(2)], runs: { 'run-2': asking(2) } });
    const ask = screen.getByTestId('ask-card');
    expect(ask).toHaveAttribute('data-active', 'true');
    expect(ask).toHaveTextContent('Cần bạn trả lời');
    expect(within(ask).queryByRole('button', { name: 'Trả lời' })).toBeNull();
    const card = screen.getByTestId('pinned-task');
    fireEvent.click(within(card).getByRole('button', { name: 'Đang trả lời' }));
    fireEvent.click(within(card).getByRole('button', { name: 'Trả lời' }));
    expect(within(card).getByRole('button', { name: 'Đang trả lời' })).toHaveAttribute('aria-pressed', 'true');
  });

  it('Spec 097: tên việc và câu hỏi đang chờ trên thẻ ghim là chữ thường một dòng, không còn markdown', () => {
    const markdown = '**Xe 51A** cần `bảo dưỡng`:\n- lốp\n- phanh [xem](cai:ticket/3)';
    const question = message({ message_id: 'msg:run-2:wait:run-2:input:1:1', author_ref: AGENT, kind: 'question',
      run_id: 'run-2', request_id: 'req-2', sequence: 5, text: markdown });
    view({ history: [opening(2, '## **Kiểm tra** `xe` chờ sạc\nchi tiết'), question], requests: [numbered(2)],
      runs: { 'run-2': asking(2) } });
    const card = screen.getByTestId('pinned-task');
    const detail = within(card).getByTestId('pinned-task-detail');
    expect(detail).toHaveTextContent('Điều phối mẫu hỏi: “Xe 51A cần bảo dưỡng: lốp phanh xem”');
    expect(detail).toHaveAttribute('title', 'Điều phối mẫu hỏi: “Xe 51A cần bảo dưỡng: lốp phanh xem”');
    expect(card).toHaveTextContent('#2Kiểm tra xe chờ sạc');
    expect(card.textContent).not.toMatch(/\*\*|`|#{2}|- /);
  });

  it('Spec 097: câu hỏi dài trên thẻ cắt ở ranh giới từ, chữ đầy đủ (không markdown) ở tooltip', () => {
    const long = `**Cần chốt** ${'lịch bảo dưỡng xe tải '.repeat(20)}trước thứ sáu`;
    const question = message({ message_id: 'msg:run-2:wait:run-2:input:1:1', author_ref: AGENT, kind: 'question',
      run_id: 'run-2', request_id: 'req-2', sequence: 5, text: long });
    view({ history: [opening(2, 'Xem lịch'), question], requests: [numbered(2)], runs: { 'run-2': asking(2) } });
    const detail = screen.getByTestId('pinned-task-detail');
    const quoted = /^Điều phối mẫu hỏi: “(Cần chốt lịch bảo dưỡng .*)”$/.exec(detail.textContent!)![1];
    expect(quoted.length).toBeLessThanOrEqual(151);
    expect(quoted.endsWith('…')).toBe(true);
    expect(['lịch', 'bảo', 'dưỡng', 'xe', 'tải']).toContain(quoted.slice(0, -1).split(' ').at(-1));
    expect(detail.getAttribute('title')).toMatch(/^Điều phối mẫu hỏi: “Cần chốt lịch bảo dưỡng .* trước thứ sáu”$/);
  });

  it('dòng "→ Đã gửi vào #n …" (task_join) là dòng mờ, không phải câu trả lời của agent', () => {
    const joined = message({ message_id: 'msg:run-7:joined', author_ref: AGENT, kind: 'joined', run_id: 'run-7',
      request_id: 'req-7', sequence: 2, text: '→ Đã gửi vào #2 Lập lịch ca sáng' });
    view({ history: [opening(7, '@sample-orchestrator ưu tiên ca sáng'), joined],
      requests: [numbered(7, { status: 'finished' })], runs: { 'run-7': run({ run_id: 'run-7', status: 'succeeded' }) } });
    expect(screen.getByTestId('joined-note')).toHaveTextContent('→ Đã gửi vào #2 Lập lịch ca sáng');
    expect(screen.queryByTestId('requester-answer')).toBeNull();
  });

  it('F3 12/10: việc vừa xong hiện "✓ Xong" rồi ẩn sau ~4 s dù workspace đọc lại giữa chừng', () => {
    vi.useFakeTimers();
    const history = [opening(1, 'Lập lịch ca sáng')];
    const { update } = view({ history, requests: [numbered(1)], runs: { 'run-1': run({ run_id: 'run-1' }) } });
    expect(screen.getAllByTestId('pinned-task')).toHaveLength(1);
    const finished = { history, requests: [numbered(1, { status: 'finished' })],
      runs: { 'run-1': run({ run_id: 'run-1', status: 'succeeded' }) } };
    update(finished);
    expect(screen.getByTestId('pinned-task-status')).toHaveTextContent('Xong');
    // Lần đọc lại workspace (mảng request mới) trước khi hết 4 s không được làm thẻ nằm lại.
    act(() => { vi.advanceTimersByTime(1000); });
    update({ ...finished, requests: [numbered(1, { status: 'finished' })] });
    act(() => { vi.advanceTimersByTime(3500); });
    expect(screen.queryByTestId('pinned-task')).toBeNull();
  });

  it('18/10: thời lượng trên thẻ chạy theo giây; việc xong thì bỏ thời lượng, không hiện "0 giây"', () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-09-25T00:00:03Z'));  // tin mở việc lúc 00:00:00
    const history = [opening(1, 'Lập lịch ca sáng')];
    const { update } = view({ history, requests: [numbered(1)], runs: { 'run-1': run({ run_id: 'run-1' }) } });
    expect(screen.getByTestId('pinned-task')).toHaveTextContent('· 3 giây');
    act(() => { vi.advanceTimersByTime(5000); });
    expect(screen.getByTestId('pinned-task')).toHaveTextContent('· 8 giây');
    update({ history, requests: [numbered(1, { status: 'finished' })],
      runs: { 'run-1': run({ run_id: 'run-1', status: 'succeeded' }) } });
    expect(screen.getByTestId('pinned-task-status')).toHaveTextContent('Xong');
    expect(screen.getByTestId('pinned-task')).not.toHaveTextContent('giây');
  });

  it('F3 12/10: request đã gửi vào việc khác (task_join) không có thẻ ghim', () => {
    const joined = message({ message_id: 'msg:run-2:joined', author_ref: AGENT, kind: 'joined', run_id: 'run-2',
      request_id: 'req-2', sequence: 3, text: '→ Đã gửi vào #1 Lập lịch ca sáng' });
    const history = [opening(1, 'Lập lịch ca sáng'), opening(2, '@sample-orchestrator bảo A02 ưu tiên ca sáng'), joined];
    const { update } = view({ history: history.slice(0, 2), requests: [numbered(1), numbered(2)],
      runs: { 'run-1': run({ run_id: 'run-1' }), 'run-2': run({ run_id: 'run-2' }) } });
    update({ history, requests: [numbered(1), numbered(2, { status: 'finished' })],
      runs: { 'run-1': run({ run_id: 'run-1' }), 'run-2': run({ run_id: 'run-2', status: 'succeeded' }) } });
    expect(screen.getAllByTestId('pinned-task').map((card) => card.getAttribute('data-number'))).toEqual(['1']);
  });
});

describe('bấm agent trong chat mở hồ sơ agent ở khung bên phải (như sơ đồ agent ở Workspace)', () => {
  const stubProfile = () => stubFetch((url) => {
    if (url.includes('/configuration')) return errorResponse(403, 'forbidden', 'Không được phép');
    if (url.includes('/api/v1/routines')) return jsonResponse({ items: [], next_cursor: null });
    return undefined;
  });
  const profile = (name: string) => screen.queryByRole('complementary', { name: `Hồ sơ ${name}` });

  it('chat riêng: bấm tên/avatar agent mở hồ sơ; "Mở cuộc trò chuyện" gọi lên App; ✕ đóng', async () => {
    stubProfile();
    const onStartAgentConversation = vi.fn();
    view({ history: [USER_MESSAGE, AGENT_MESSAGE], onStartAgentConversation });
    const openers = screen.getAllByRole('button', { name: 'Xem hồ sơ Điều phối mẫu' });
    expect(openers).toHaveLength(2); // avatar và tên ở đầu hàng tin
    fireEvent.click(openers[1]);
    const pane = await screen.findByTestId('agent-profile-pane');
    expect(profile('Điều phối mẫu')).toBeInTheDocument();
    fireEvent.click(within(pane).getByRole('button', { name: 'Mở cuộc trò chuyện' }));
    expect(onStartAgentConversation).toHaveBeenCalledWith(AGENT);
    fireEvent.click(within(pane).getByRole('button', { name: 'Đóng' }));
    expect(screen.queryByTestId('agent-profile-pane')).toBeNull();
  });

  it('@nhắc agent trong tin bấm được, mở hồ sơ agent được nhắc', async () => {
    stubProfile();
    const mention = message({ message_id: 'msg-mention', text: '@Phân tích mẫu xem tồn kho', addressed_to: ['agent:stock-analyst'] });
    view({ history: [mention] });
    fireEvent.click(screen.getByRole('button', { name: '@Phân tích mẫu' }));
    expect(await screen.findByTestId('agent-profile-pane')).toBeInTheDocument();
    expect(profile('Phân tích mẫu')).toBeInTheDocument();
  });

  it('phòng: bảng thành viên — bấm agent đóng bảng và mở hồ sơ agent', async () => {
    stubProfile();
    const room = { room_id: 'phong-mau', name: 'Phòng mẫu', lead_agent_id: AGENT, agent_ids: ['stock-analyst'],
      conversation_id: 'conv-1', members: [] } as unknown as Props['room'];
    view({ room, conversation: { conversation_id: 'conv-1', target_agent_id: AGENT, created_at: '2026-09-25T00:00:00Z',
      title: null, version: 1, kind: 'room', room_id: 'phong-mau' } as Props['conversation'] });
    fireEvent.click(screen.getByRole('button', { name: 'Thành viên (2)' }));
    fireEvent.click(screen.getByRole('button', { name: 'Xem hồ sơ Phân tích mẫu' }));
    expect(screen.queryByRole('list', { name: 'Agent' })).toBeNull();
    expect(await screen.findByTestId('agent-profile-pane')).toBeInTheDocument();
    expect(profile('Phân tích mẫu')).toBeInTheDocument();
  });
});

describe('ConversationView — nút giao việc trong artifact (Spec 068 §7.5)', () => {
  const CARD = '<!--cai-artifact {"title":"Sẵn sàng"}-->\n<button data-cai-action="Giao xưởng khôi phục xe">Giao</button>';
  const card = { file_id: 'cf_w', name: 'san-sang.artifact.html', mime_type: 'text/html', kind: 'text', size_bytes: 80, deleted: false } as const;
  const asked = message({ message_id: 'msg-u1', text: 'Cho toi the', requester_ref: MANAGER });
  const answer = message({ message_id: 'msg:run-1:final', author_ref: AGENT, kind: 'result', text: 'Day la the', sequence: 3,
    run_id: 'run-1', requester_ref: MANAGER, attachments: [card] });
  const base = { history: [asked, answer], requests: [{ ...REQUEST, status: 'finished' } as RequestView],
    runs: { 'run-1': run({ status: 'succeeded' }) } };
  const roomConversation = { conversation_id: 'conv-1', target_agent_id: AGENT, created_at: '2026-09-25T00:00:00Z',
    title: null, version: 1, kind: 'room', room_id: 'phong-mau' } as Props['conversation'];

  /** File thẻ (nội dung tải lúc thẻ hiện) phải được stub trước khi dựng hội thoại. */
  const stubCardFile = () => stubFetch((url) => (url.includes('/files/cf_w/content')
    ? new Response(CARD, { headers: { 'content-type': 'text/html' } }) : undefined));

  async function clickCardButton(container: HTMLElement) {
    const frame = await waitFor(() => {
      const found = container.querySelector('[data-testid="artifact-attachment"] iframe');
      if (!found) throw new Error('thẻ chưa hiện');
      return found as HTMLIFrameElement;
    });
    const nonce = /var n="([^"]+)"/.exec(frame.getAttribute('srcdoc') ?? '')?.[1];
    await act(async () => {});  // để effect đăng ký lắng nghe tin của thẻ chạy xong trước khi "bấm"
    act(() => {
      window.dispatchEvent(new MessageEvent('message', {
        data: { type: 'cai-card:action', prompt: 'Giao xưởng khôi phục xe', nonce }, source: frame.contentWindow }));
    });
  }

  it('hội thoại riêng: gửi câu giao việc như người dùng gõ, tới agent đã dựng thẻ (mention agent)', async () => {
    const onSendMessage = vi.fn();
    stubCardFile();
    const { container } = view({ ...base, onSendMessage });
    await clickCardButton(container);
    expect(onSendMessage).toHaveBeenCalledTimes(1);
    expect(onSendMessage).toHaveBeenCalledWith('Giao xưởng khôi phục xe', [`agent:${AGENT}`]);
  });

  it('phòng nhóm: câu giao việc kèm @tên agent (tin không nhắc agent chỉ là tin giữa người, không tạo request)', async () => {
    const onSendMessage = vi.fn();
    stubCardFile();
    const { container } = view({ ...base, conversation: roomConversation, onSendMessage });
    await clickCardButton(container);
    expect(onSendMessage).toHaveBeenCalledWith('@Điều phối mẫu Giao xưởng khôi phục xe', [`agent:${AGENT}`]);
  });

  it('đang gửi tin khác: không gửi thêm (như khung soạn)', async () => {
    const onSendMessage = vi.fn();
    stubCardFile();
    const { container } = view({ ...base, sending: true, onSendMessage });
    await clickCardButton(container);
    expect(onSendMessage).not.toHaveBeenCalled();
  });
});

describe('Spec 086: thẻ trắc nghiệm trong tin câu hỏi', () => {
  const OTHER = 'user-sample-reviewer';
  const OBSERVER = 'user-sample-observer';
  const CHOICES = [{ header: 'Kho', question: 'Kiểm kho nào trước?',
    options: [{ label: 'Kho A', description: 'Gần cảng' }, { label: 'Kho B', recommended: true }] }];
  const waiting = (overrides: Partial<RunView> = {}) => run({ status: 'waiting_human', wait_reason: 'input',
    wait_id: 'run-1:input:1', wait_revision: 1, ...overrides });
  const question = (overrides: Partial<Message> = {}) => message({ message_id: 'msg:run-1:wait:run-1:input:1:1',
    author_ref: AGENT, kind: 'question', sequence: 2, run_id: 'run-1', text: 'Cần chốt kho trước khi kiểm.',
    choices: CHOICES, ...overrides });
  const card = () => screen.getByTestId('ask-card');
  const choiceCard = () => within(card()).getByTestId('choice-card');

  it('chat riêng: bấm phương án trên thẻ → một reply `choice_answers`; "Hoặc trả lời bằng chữ" thay nút "Trả lời"', async () => {
    const onChoiceReply = vi.fn(async () => null);
    const onReply = vi.fn();
    const asking = waiting();
    view({ history: [USER_MESSAGE, question()], requests: [REQUEST], runs: { 'run-1': asking }, onChoiceReply, onReply });
    expect(card()).toHaveAttribute('data-active', 'true');
    expect(card()).toHaveTextContent('Cần bạn trả lời');
    expect(card()).toHaveTextContent('Cần chốt kho trước khi kiểm.');
    expect(choiceCard()).toHaveTextContent('Kiểm kho nào trước?');
    expect(within(card()).queryByRole('button', { name: 'Trả lời' })).toBeNull();

    fireEvent.click(within(choiceCard()).getByRole('button', { name: 'Hoặc trả lời bằng chữ' }));
    expect(screen.getByRole('combobox', { name: 'Trả lời câu hỏi của agent' })).toHaveFocus();
    await act(async () => { fireEvent.click(within(choiceCard()).getByRole('button', { name: /^Kho B/ })); });
    expect(onChoiceReply).toHaveBeenCalledTimes(1);
    expect(onChoiceReply).toHaveBeenCalledWith(asking, [{ question_index: 0, selected: [1] }]);
    expect(onReply).not.toHaveBeenCalled();
  });

  it('đang gửi trả lời (replyPending): thẻ khóa', () => {
    view({ history: [USER_MESSAGE, question()], requests: [REQUEST], runs: { 'run-1': waiting() },
      onChoiceReply: vi.fn(async () => null), replyPending: true });
    expect(within(choiceCard()).getByRole('button', { name: /^Kho A/ })).toBeDisabled();
  });

  it('đã trả lời: thẻ gọn còn câu dẫn; tin trả lời server dựng hiện ngay dưới', () => {
    const reply = message({ message_id: 'msg-reply', text: 'Kho: Kho B', sequence: 3, run_id: 'run-1' });
    view({ history: [USER_MESSAGE, question(), reply], requests: [REQUEST], runs: { 'run-1': run() },
      onChoiceReply: vi.fn(async () => null) });
    expect(card()).toHaveAttribute('data-active', 'false');
    expect(card()).toHaveTextContent(/Cần chốt kho trước khi kiểm\.$/);
    expect(card()).not.toHaveTextContent('Kiểm kho nào trước?');
    expect(screen.queryByTestId('choice-card')).toBeNull();
    expect(screen.getAllByTestId('message-text').map((node) => node.textContent)).toContain('Kho: Kho B');
  });

  it('tin trả lời trên thẻ trắc nghiệm hiện thành một thẻ hỏi–đáp: mỗi câu hai dòng (câu hỏi, lựa chọn), không phải chữ', () => {
    const reply = message({ message_id: 'msg-reply', text: 'Kho: Kho B', sequence: 3, run_id: 'run-1',
      choice_answers: [{ header: 'Kho', question: 'Kiểm kho nào trước?', answers: ['Kho B'], other_text: 'cả kho C' }] });
    view({ history: [USER_MESSAGE, question(), reply], requests: [REQUEST], runs: { 'run-1': run() },
      onChoiceReply: vi.fn(async () => null) });
    const answerCard = screen.getByTestId('choice-answer-card');
    const item = within(answerCard).getByTestId('choice-answer');
    expect([...item.children].map((node) => node.textContent)).toEqual(['Kiểm kho nào trước?', '→Kho B, Khác: cả kho C']);
    expect(screen.getAllByTestId('message-text').map((node) => node.textContent)).not.toContain('Kho: Kho B');
    // Thu gọn: chỉ còn một dòng tóm tắt câu trả lời; bấm lại thì mở.
    const toggle = within(answerCard).getByTestId('choice-answer-toggle');
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(within(answerCard).queryByTestId('choice-answer')).toBeNull();
    expect(toggle).toHaveTextContent('Câu trả lời của bạn · 1 câuKho B, Khác: cả kho C');
    fireEvent.click(toggle);
    expect(within(answerCard).getByTestId('choice-answer')).toBeInTheDocument();
  });

  it('không có `onChoiceReply`: thẻ chỉ xem, nút "Trả lời" như cũ', () => {
    view({ history: [USER_MESSAGE, question()], requests: [REQUEST], runs: { 'run-1': waiting() } });
    expect(choiceCard()).toHaveAttribute('data-readonly', 'true');
    expect(within(card()).getByRole('button', { name: 'Trả lời' })).toBeInTheDocument();
  });

  describe('phòng (`ask_member`)', () => {
    const roomConversation = { conversation_id: 'conv-1', target_agent_id: AGENT, created_at: '2026-09-25T00:00:00Z',
      title: null, version: 1, kind: 'room', room_id: 'phong-mau' } as Props['conversation'];
    const ROOM = { room_id: 'phong-mau', name: 'Phòng mẫu', lead_agent_id: AGENT, agent_ids: [], conversation_id: 'conv-1',
      members: [
        { principal_id: MANAGER, display_name: 'Trưởng vận hành kho', color_index: 2, position: 'Quản lý kho' },
        { principal_id: OTHER, display_name: 'Người duyệt mẫu', color_index: 4, position: 'Duyệt' },
        { principal_id: OBSERVER, display_name: 'Người xem mẫu', color_index: 5, position: 'Xem' },
      ] } as unknown as Props['room'];
    const asking = waiting({ wait_id: 'run-1:member:1', wait_addressee: OTHER });
    const memberQuestion = question({ message_id: 'msg:run-1:wait:run-1:member:1:1', addressed_to: [`user:${OTHER}`] });
    const persona = (id: string) => DEV_PERSONAS[id] ?? { ...DEV_PERSONAS[MANAGER], id };
    const roomView = (viewer: string, extra: Partial<Props> = {}) => view({ conversation: roomConversation, room: ROOM,
      history: [USER_MESSAGE, memberQuestion], requests: [REQUEST], runs: { 'run-1': asking },
      currentPersona: persona(viewer), onChoiceReply: vi.fn(async () => null), ...extra });

    it('người được hỏi bấm được phương án', async () => {
      const onChoiceReply = vi.fn(async () => null);
      roomView(OTHER, { onChoiceReply });
      expect(card()).toHaveTextContent('Cần bạn trả lời');
      expect(within(card()).queryByRole('button', { name: 'Trả lời' })).toBeNull();
      await act(async () => { fireEvent.click(within(choiceCard()).getByRole('button', { name: /^Kho A/ })); });
      expect(onChoiceReply).toHaveBeenCalledWith(asking, [{ question_index: 0, selected: [0] }]);
    });

    it('requester bấm được (trả lời thay), vẫn có "Trả lời thay" và "Bỏ chờ"', async () => {
      const onChoiceReply = vi.fn(async () => null);
      const onReply = vi.fn();
      roomView(MANAGER, { onChoiceReply, onReply });
      expect(card()).toHaveTextContent(`Đang chờ ${OTHER} trả lời`);
      const actions = screen.getByTestId('member-question-actions');
      expect(within(actions).getByRole('button', { name: 'Trả lời thay' })).toBeInTheDocument();
      // "Trả lời thay" đã gắn khung soạn: thẻ không lặp dòng "Hoặc trả lời bằng chữ".
      expect(within(choiceCard()).queryByRole('button', { name: 'Hoặc trả lời bằng chữ' })).toBeNull();
      await act(async () => { fireEvent.click(within(choiceCard()).getByRole('button', { name: /^Kho B/ })); });
      expect(onChoiceReply).toHaveBeenCalledWith(asking, [{ question_index: 0, selected: [1] }]);
      fireEvent.click(within(actions).getByRole('button', { name: 'Bỏ chờ' }));
      expect(onReply).toHaveBeenCalledWith(asking, expect.stringContaining(`Không có câu trả lời của ${OTHER}`));
    });

    it('Spec 097: dòng câu hỏi đang chờ trong khung soạn (phòng) là chữ thường', () => {
      roomView(OTHER, { history: [USER_MESSAGE, question({ message_id: 'msg:run-1:wait:run-1:member:1:1',
        addressed_to: [`user:${OTHER}`], choices: undefined,
        text: '**Xe 51A** cần `bảo dưỡng`:\n- lốp\n- phanh [xem](cai:ticket/3)' })] });
      fireEvent.click(within(card()).getByRole('button', { name: 'Trả lời' }));
      const line = within(screen.getByTestId('reply-to')).getByTestId('wait-question');
      expect(line).toHaveTextContent('“Xe 51A cần bảo dưỡng: lốp phanh xem”');
      expect(line).toHaveAttribute('title', 'Xe 51A cần bảo dưỡng: lốp phanh xem');
    });

    it('thành viên khác chỉ xem câu hỏi và phương án, không có nút', () => {
      roomView(OBSERVER);
      expect(choiceCard()).toHaveAttribute('data-readonly', 'true');
      expect(choiceCard()).toHaveTextContent('Kiểm kho nào trước?');
      expect(within(card()).queryAllByRole('button')).toHaveLength(0);
    });
  });
});
