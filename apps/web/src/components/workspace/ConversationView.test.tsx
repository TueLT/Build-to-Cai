import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError, type Message, type RequestView, type RunView } from '../../api/client';
import { DEV_PERSONAS } from '../../api/identities';
import { WithDirectory, MANAGER, task } from '../../test/fixtures';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';
import { formatPausedSince } from './pausedSince';
import { changeLanguage } from '../../i18n';
import { ConversationView } from './ConversationView';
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
    server_origin: 'https://sheets.example.test', tool_id: 'sheets.update_cells',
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
    targetAgentId: AGENT, onChangeTargetAgent: vi.fn(), history: [], outbox: [], requests: [], runs: {},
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
  const value: WorkspaceStream = {
    revision: 0, status: 'live', retry: vi.fn(),
    subscribeAnswerDeltas: (listener) => { listeners.add(listener); return () => { listeners.delete(listener); }; },
    subscribeReasoningDeltas: () => () => {}, subscribeActivity: () => () => {},
  };
  const push = (delta: Partial<AnswerDelta> & Pick<AnswerDelta, 'seq' | 'delta'>) => act(() => {
    for (const listener of listeners) listener({ kind: 'delta', delta: {
      conversation_id: 'conv-1', run_id: 'run-1', stream_id: 'stream-1', done: false, final: null, ...delta,
    } });
  });
  const reset = () => act(() => { for (const listener of listeners) listener({ kind: 'reset' }); });
  return { value, push, reset };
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

  it('tin đang xếp hàng sau request chờ duyệt: hiện lý do và link mở đúng phiếu (pop-up trong hội thoại)', async () => {
    const onOpenApproval = vi.fn();
    const stub = stubFetch((url) => (url.endsWith('/approvals/prop-1') ? jsonResponse(APPROVAL_VIEW) : undefined));
    view({ history: [USER_MESSAGE, QUEUED_MESSAGE], runs: { 'run-1': approval }, onOpenApproval, requests: [REQUEST,
      queued({ position: 1, ahead_active: true, ahead_request_id: 'req-1', ahead_status: 'waiting_human',
        wait_reason: 'approval', waiting_on_viewer: true, proposal_id: 'prop-1' })] });
    expect(screen.getByText('Đang xếp hàng sau yêu cầu trước — đang chờ bạn duyệt')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Mở phiếu duyệt đang chờ' }));
    expect(await screen.findByRole('dialog', { name: 'Cập nhật giá 12 SKU' })).toBeInTheDocument();
    expect(stub.callsTo('/approvals/prop-1')).toHaveLength(1);
    // Màn duyệt đầy đủ chỉ mở khi người dùng chọn "Xem chi tiết đầy đủ".
    expect(onOpenApproval).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Xem chi tiết đầy đủ' }));
    expect(onOpenApproval).toHaveBeenCalledWith('prop-1');
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('không có quyền xem request phía trước: chỉ "đang xếp hàng", không link; câu hỏi đang chờ có link cuộn', () => {
    const { update } = view({ history: [USER_MESSAGE, QUEUED_MESSAGE], runs: { 'run-1': approval },
      requests: [REQUEST, queued({ position: 1, ahead_active: true })] });
    expect(screen.getByText('Đang xếp hàng sau yêu cầu trước')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Mở phiếu duyệt đang chờ' })).toBeNull();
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
  it('mọi tin căn trái: avatar · tên · AGENT · giờ; tin của chính mình cũng có đầu hàng; tooltip tên là mô tả, không phải id', () => {
    view({ history: [USER_MESSAGE, AGENT_MESSAGE] });
    expect(screen.getByRole('log', { name: 'Nội dung hội thoại' })).toBeInTheDocument();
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
    expect(within(own).getByTestId('person-avatar')).toHaveTextContent('TK');
    // Vạch ngày trước tin đầu tiên.
    expect(screen.getAllByTestId('day-divider')).toHaveLength(1);
  });

  it('gộp tin liền nhau của cùng người trong 5 phút (không lặp đầu hàng, giờ ở lề trái); quá 5 phút thì có đầu hàng mới', () => {
    const at = (minute: number) => `2026-09-25T00:${String(minute).padStart(2, '0')}:00Z`;
    view({ history: [
      message({ message_id: 'm1', text: 'Mot', created_at: at(0) }),
      message({ message_id: 'm2', text: 'Hai', sequence: 2, created_at: at(3) }),
      message({ message_id: 'm3', text: 'Ba', sequence: 3, created_at: at(9) }),
    ] });
    const rows = screen.getAllByRole('article', { name: 'Tin nhắn từ Trưởng vận hành kho' });
    expect(rows.map((row) => !!within(row).queryByTestId('message-head'))).toEqual([true, false, true]);
    expect(rows[1].querySelector('.msg-gutter-time')).toHaveTextContent(formatClock(at(3)));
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

  it('tin agent không bong bóng; tin người dùng cũng không bong bóng; thanh thao tác (chép, tải, xem các bước) chỉ hiện khi rê chuột/focus', () => {
    view({ history: [USER_MESSAGE, FINAL_MESSAGE], requests: [REQUEST], runs: { 'run-1': run({ status: 'succeeded' }) } });
    const agent = screen.getByRole('article', { name: 'Tin nhắn từ Điều phối mẫu' });
    expect(agent.querySelector('.markdown')).toHaveClass('w-full');
    // Phản hồi #10: nút nằm trong thanh thao tác của hàng (ẩn tới khi rê chuột/focus — CSS `.msg-tools`), vẫn Tab tới được.
    const toolbar = within(agent).getByRole('toolbar', { name: 'Thao tác với tin' });
    expect(toolbar).toHaveClass('msg-tools');
    expect(within(toolbar).getByTestId('answer-actions')).toBeInTheDocument();
    expect(within(toolbar).getByRole('button', { name: 'Sao chép câu trả lời' })).toBeInTheDocument();
    expect(within(toolbar).getByRole('button', { name: 'Tải câu trả lời (.md)' })).toBeInTheDocument();
    // "Xem các bước" mở dòng lượt của run.
    expect(screen.getByTestId('activity-summary')).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(within(toolbar).getByRole('button', { name: 'Xem các bước' }));
    expect(screen.getByTestId('activity-summary')).toHaveAttribute('aria-expanded', 'true');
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

  it('vừa gửi, chưa có run: hiện ba chấm; có run thì chỉ còn dòng tóm tắt của khối hoạt động', () => {
    const { update } = view({ history: [USER_MESSAGE], requests: [{ ...REQUEST, run_id: null }] });
    expect(screen.getByTestId('typing-indicator')).toBeInTheDocument();
    update(RUNNING);
    expect(screen.queryByTestId('typing-indicator')).toBeNull();
    // Tên agent ở đầu hàng; dòng lượt chỉ còn trạng thái (vòng quay khi agent đang làm).
    expect(screen.getByTestId('activity-summary')).toHaveTextContent(/^đang làm$/);
    expect(screen.getByTestId('activity-summary').querySelector('.spin')).not.toBeNull();
  });

  it('run chờ người ở request khác không chặn ba chấm của request vừa gửi', () => {
    const waiting = run({ run_id: 'run-0', status: 'waiting_human', wait_reason: 'approval', wait_id: 'p', wait_revision: 1,
      proposal_id: 'p' });
    view({ history: [USER_MESSAGE], runs: { 'run-0': waiting }, requests: [
      { ...REQUEST, request_id: 'req-0', run_id: 'run-0', requester_id: 'user-khac' } as RequestView,
      { ...REQUEST, run_id: null },
    ] });
    expect(screen.getByTestId('typing-indicator')).toBeInTheDocument();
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

  it('Spec 055: việc agent gốc giao là thẻ việc (luồng) dưới dòng lượt của agent (hội thoại cũ: theo lúc tạo assignment)', () => {
    const stub = stubFetch(() => undefined);
    view({ history: flow, requests: [REQUEST], runs: doneRuns, threads: [doneThread], onOpenThread: vi.fn() });
    const line = screen.getByTestId('task-line');
    expect(within(line).getByTestId('task-head')).toHaveTextContent('@sample-analystDoc so lieu kho');
    // Wireframe: "✓ N bước · trả lời cuối HH:mm · Xem luồng" (chưa đọc dòng hoạt động thì chưa có số bước).
    expect(within(line).getByTestId('task-status')).toHaveTextContent(`✓trả lời cuối ${formatClock(doneThread.updated_at)}`);
    expect(line).toHaveTextContent('Xem luồng');
    const summary = screen.getByTestId('activity-summary');
    // Dòng lượt của agent gốc: "✓ Xong · <thời lượng>" (tên agent ở đầu hàng; không lặp trạng thái của thẻ việc — U-05).
    expect(summary).toHaveTextContent('Xong · 5m 00s');
    expect(summary).toHaveAttribute('data-tone', 'done');
    // Thứ tự: tin của người < dòng lượt < thẻ việc < câu trả lời.
    expect(follows(screen.getByText('Xin chao'), summary)).toBe(true);
    expect(follows(summary, line)).toBe(true);
    expect(follows(line, screen.getByText(REPLY_TEXT))).toBe(true);
    // Khối mở ra không còn liệt kê việc con; không tải việc khi chưa mở.
    fireEvent.click(summary);
    const block = screen.getByRole('region', { name: 'Hoạt động của Điều phối mẫu' });
    expect(within(block).queryByText('Doc so lieu kho')).toBeNull();
    expect(stub.callsTo('/threads/asg-1')).toHaveLength(0);
  });

  it('Spec 055: tin giao việc đặt dòng việc đúng lúc giao; nhiều con song song là nhiều dòng liên tiếp', () => {
    stubFetch(() => undefined);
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
    expect(within(lines[1]).getByTestId('task-head')).toHaveTextContent('@Phân tích mẫuDoc quy dinh');
    // Câu tiến độ của agent gốc nằm trong dòng lượt (đứng trên các thẻ việc), không đứng riêng.
    expect(screen.queryByTestId('progress-note')).toBeNull();
    expect(follows(screen.getByTestId('activity-summary'), lines[0])).toBe(true);
    expect(screen.getByTestId('activity-summary')).toHaveTextContent('Xong');
    // Tin giao việc không hiện thêm thành tin riêng.
    expect(screen.queryByText('Doc so lieu kho', { selector: 'p' })).toBeNull();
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
    // Kết quả của con chỉ trong luồng; thẻ việc nói "✓ … trả lời cuối HH:mm".
    expect(within(screen.getByTestId('task-line')).getByTestId('task-status')).toHaveTextContent('trả lời cuối');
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

  it('câu hỏi đang chờ chính viewer: khối thu gọn vẫn ghi "chờ bạn trả lời"; dòng việc cũng vậy', () => {
    stubFetch(() => undefined);
    const waiting = run({ run_id: 'run-child', agent_ref: CHILD, status: 'waiting_human', wait_reason: 'input',
      wait_id: 'run-child:input:1', wait_revision: 1 });
    view({ history, requests: [REQUEST], runs: { 'run-1': root, 'run-child': waiting }, threads: [thread], onOpenThread: vi.fn() });
    // Phản hồi #13: "Đang chờ bạn trả lời"; đồng hồ tĩnh, không vòng quay.
    expect(screen.getByTestId('activity-summary')).toHaveTextContent('Đang chờ bạn trả lời');
    expect(screen.getByTestId('activity-summary').querySelector('.spin')).toBeNull();
    const status = within(screen.getByTestId('task-line')).getByTestId('task-status');
    expect(status).toHaveTextContent('Đang chờ bạn trả lời');
    expect(status.querySelector('.spin')).toBeNull();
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

  it('lượt nhắn tiếp: tin chỉ ở khung luồng (sau vạch "tiếp nối"); thẻ việc nói "1 trao đổi tiếp" + trạng thái; trả lời trong khung luồng', async () => {
    const onReply = vi.fn();
    stubFetch((url) => (url.includes('/conversations/conv-1/threads/asg-1') ? jsonResponse({ ...doneThread,
      objective: 'Doc so lieu kho', items: [threadItem('result', CHILD, 'So lieu kho a on dinh')] }) : undefined));
    view({ history: [...flow, followUpText, followUpQuestion], requests: [{ ...REQUEST, status: 'finished' } as RequestView,
      followUpRequest], runs: { ...doneRuns, 'run-f': followUpRun }, threads: [doneThread], onOpenThread: vi.fn(),
      onFollowUpTask: vi.fn(), onReply });
    const log = screen.getByRole('log', { name: 'Nội dung hội thoại' });
    expect(within(log).queryByText('Xem them kho b')).toBeNull();
    expect(within(log).queryByText('Kho b o dau?')).toBeNull();
    const extra = within(screen.getByTestId('task-line')).getByTestId('task-followups');
    expect(extra).toHaveTextContent('1 trao đổi tiếp');
    expect(within(extra).getByTestId('follow-up-status')).toHaveTextContent('Đang chờ bạn trả lời');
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

  it('bảng Tiến độ/Đầu ra: mỗi kết quả con một dòng (agent, trạng thái, trích đoạn) mở trao đổi, không chép toàn văn', () => {
    const onOpenThread = vi.fn();
    const done = run({ run_id: 'run-child', agent_ref: CHILD, status: 'succeeded' });
    view({ history: [USER_MESSAGE], requests: [REQUEST], runs: { 'run-1': root, 'run-child': done }, onOpenThread,
      threads: [{ ...thread, status: 'done', wait_reason: null, with_state: 'done', with_ref: null,
        result_preview: 'So lieu kho a on dinh' }] });
    fireEvent.click(screen.getByRole('button', { name: 'Hiện bảng tiến độ' }));
    const rows = screen.getByRole('list', { name: 'Kết quả của agent con' });
    expect(within(rows).getByTestId('result-excerpt')).toHaveTextContent('So lieu kho a on dinh');
    expect(within(rows).getByTestId('thread-status')).toHaveTextContent('xong');
    stubFetch(() => undefined);
    fireEvent.click(within(rows).getByRole('button'));
    expect(screen.getByRole('complementary', { name: 'Việc của agent' })).toBeInTheDocument();
    expect(onOpenThread).not.toHaveBeenCalled();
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
  const CHILD_ONLY = [tool('drive_search', 2), tool('sheets_outline', 3), corpus('kho-quy-dinh')];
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

  it('nguồn: "Chi tiết & nguồn" chỉ đếm nguồn agent gốc tự dẫn; không có dòng tool/corpus của agent con', () => {
    stubFetch(() => undefined);
    view({ history: [USER_MESSAGE, answer], requests: [REQUEST], runs: RUNS, threads: THREADS, onOpenThread: vi.fn() });
    const details = screen.getByRole('group', { name: 'Chi tiết và nguồn của câu trả lời' });
    expect(screen.queryByRole('button', { name: /Xem kết quả tool/ })).toBeNull();
    expect(screen.queryByText(/Nguồn: /)).toBeNull();
    // Spec 054 §4: nguồn nằm trong mục thu gọn "Chi tiết & nguồn" (đếm nguồn ngay trên nút).
    fireEvent.click(within(details).getByRole('button', { name: 'Chi tiết & nguồn · 1 nguồn' }));
    const sources = within(details).getByRole('group', { name: 'Nguồn của tin nhắn' });
    expect(within(sources).getAllByRole('button', { name: /Xem kết quả tool/ }).map((button) => button.textContent)).toEqual([
      'Xem kết quả tool: export_kho']);
    expect(within(sources).queryByText(/drive_search|sheets_outline|kho-quy-dinh/)).toBeNull();
  });

  it('sandbox của agent con không hiện ở hội thoại chính (không gọi API); chỉ có dòng việc cho agent con trực tiếp', () => {
    const stub = stubFetch(() => undefined);
    view({ history: [USER_MESSAGE, answer], requests: [REQUEST], runs: RUNS, threads: THREADS, onOpenThread: vi.fn() });
    fireEvent.click(screen.getByTestId('activity-summary'));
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
    fireEvent.click(screen.getByTestId('activity-summary'));
    fireEvent.click(await screen.findByTestId('timeline-summary'));
    const tree = screen.getByRole('list', { name: 'Các bước của yêu cầu' });
    expect(within(tree).getAllByTestId('timeline-step')).toHaveLength(1);
    expect(within(tree).getByTestId('timeline-delegation')).toBeInTheDocument();
    expect(within(tree).queryByTestId('timeline-tool')).toBeNull();
    expect(within(tree).getByTestId('timeline-thread-link')).toBeInTheDocument();
  });
});

describe('ConversationView — bảng tiến độ ở màn hẹp', () => {
  it('màn hẹp: bảng đóng mặc định; mở thì nằm trong vùng tin nhắn, khung soạn tin vẫn dùng được', () => {
    view({ history: [USER_MESSAGE], requests: [REQUEST], runs: { 'run-1': run() } });
    expect(screen.queryByRole('complementary', { name: 'Tiến độ, đầu ra và ngữ cảnh' })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Hiện bảng tiến độ' }));
    const panel = screen.getByRole('complementary', { name: 'Tiến độ, đầu ra và ngữ cảnh' });
    const composerForm = screen.getByRole('combobox', { name: 'Nhập yêu cầu gửi cho agent…' }).closest('form')!;
    // Lớp phủ và khung soạn tin là hai nhánh tách biệt: lớp phủ không chứa và không nằm sau khung soạn tin.
    expect(panel.contains(composerForm)).toBe(false);
    expect(panel.compareDocumentPosition(composerForm) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(panel).getByText('Tiến độ')).toBeInTheDocument();
  });

  it('màn rộng: bảng cũng đóng mặc định; mở thì nằm cạnh khung chat, ngoài vùng tin nhắn', () => {
    vi.stubGlobal('matchMedia', (query: string) => ({
      matches: true, media: query, addEventListener: vi.fn(), removeEventListener: vi.fn(),
    }));
    view({ history: [USER_MESSAGE], requests: [REQUEST], runs: { 'run-1': run() } });
    expect(screen.queryByRole('complementary', { name: 'Tiến độ, đầu ra và ngữ cảnh' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Hiện bảng tiến độ' }));
    const panel = screen.getByRole('complementary', { name: 'Tiến độ, đầu ra và ngữ cảnh' });
    expect(screen.getByRole('log').parentElement!.contains(panel)).toBe(false);
    expect(screen.getByRole('button', { name: 'Ẩn bảng tiến độ' })).toHaveAttribute('aria-pressed', 'true');
    vi.unstubAllGlobals();
  });
});

describe('ConversationView — một khối hoạt động thu gọn cho mỗi request', () => {
  it('mặc định chỉ một dòng tóm tắt, không tải bước chạy; mục cần hành động (duyệt, hủy) vẫn hiện', async () => {
    const stub = stubFetch((url) => (url.endsWith('/approvals/prop-1') ? jsonResponse(APPROVAL_VIEW) : undefined));
    const approval = run({ status: 'waiting_human', wait_reason: 'approval', wait_id: 'prop-1', wait_revision: 1,
      proposal_id: 'prop-1' });
    view({ history: [USER_MESSAGE], requests: [REQUEST], runs: { 'run-1': approval }, onCancelWaiting: vi.fn() });
    expect(screen.getAllByRole('region', { name: /^Hoạt động của / })).toHaveLength(1);
    expect(screen.getByTestId('activity-summary')).toHaveAttribute('aria-expanded', 'false');
    expect(screen.getByTestId('activity-summary')).toHaveTextContent('Chờ bạn duyệt đề xuất');
    expect(stub.callsTo('/activity')).toHaveLength(0);
    expect(screen.getByRole('button', { name: 'Hủy yêu cầu đang chờ' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Mở phiếu duyệt' }));
    const dialog = await screen.findByRole('dialog', { name: 'Cập nhật giá 12 SKU' });
    // Agent xin duyệt lấy từ run đang chờ phiếu.
    expect(dialog).toHaveTextContent('Điều phối mẫu xin bạn duyệt');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Đóng' }));
    expect(screen.queryByRole('dialog')).toBeNull();

    fireEvent.click(screen.getByTestId('activity-summary'));
    expect(screen.getByTestId('activity-summary')).toHaveAttribute('aria-expanded', 'true');
    expect(stub.callsTo('/runs/run-1/activity')).toHaveLength(1);
  });

  it('run xong có câu trả lời: khối đứng yên dưới tin giao việc (trên câu trả lời), giữ trạng thái mở', () => {
    stubFetch(() => undefined);
    const { update } = view(RUNNING);
    fireEvent.click(screen.getByTestId('activity-summary'));
    update({ ...RUNNING, history: [USER_MESSAGE, FINAL_MESSAGE], runs: { 'run-1': run({ status: 'succeeded', version: 2 }) } });
    const block = screen.getByRole('region', { name: /^Hoạt động của / });
    const answer = screen.getByRole('article', { name: 'Tin nhắn từ Điều phối mẫu' });
    expect(block.compareDocumentPosition(answer) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByTestId('activity-summary')).toHaveAttribute('aria-expanded', 'true');
  });
});

describe('ConversationView — sandbox chạy code (Spec 024)', () => {
  it('run có has_sandbox thì hiện khối code đã chạy (thu gọn); run không có thì không gọi API', async () => {
    const stub = stubFetch((url) => (url.includes('/runs/run-1/sandbox-executions') ? jsonResponse({
      run_id: 'run-1', items: [{ call_id: 'ci_1', source_id: 'sandbox:ci_1', agent_ref: AGENT, status: 'completed',
        code: 'print(1)', outputs: [{ type: 'logs', logs: '1' }], files: [], produced_files: [], duration_ms: 900,
        created_at: '2026-09-29T08:00:00Z', withheld: false }],
    }) : undefined));
    view({ history: [USER_MESSAGE], requests: [REQUEST], runs: { 'run-1': run({ status: 'succeeded', has_sandbox: true }) } });
    // Sandbox là chi tiết kỹ thuật: nằm trong khối hoạt động, chỉ tải khi mở khối.
    expect(stub.callsTo('/sandbox-executions')).toHaveLength(0);
    fireEvent.click(screen.getByTestId('activity-summary'));
    const region = await screen.findByRole('region', { name: /Chạy code trong sandbox/ });
    expect(within(region).getByText('1 lần chạy')).toBeInTheDocument();
    expect(within(region).queryByText('print(1)')).toBeNull();
    stub.calls.length = 0;
    view({ history: [USER_MESSAGE], requests: [REQUEST], runs: { 'run-1': run({ status: 'succeeded' }) } });
    fireEvent.click(screen.getAllByTestId('activity-summary')[1]);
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

    fireEvent.click(screen.getByRole('button', { name: 'Cuộn xuống tin mới nhất' }));
    expect(scrollTo).toHaveBeenCalledWith({ top: 1000, behavior: 'smooth' });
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

  it('thẻ gợi ý chỉ điền vào ô nhập và focus, không gửi', () => {
    const onSendMessage = vi.fn();
    view({ onSendMessage });
    fireEvent.click(screen.getByRole('button', { name: /Đặt câu hỏi/ }));
    const input = screen.getByRole('combobox', { name: 'Nhập yêu cầu gửi cho agent…' });
    expect(input).toHaveValue('Giải thích tình hình hiện tại và đề xuất các bước tiếp theo.');
    expect(input).toHaveFocus();
    expect(onSendMessage).not.toHaveBeenCalled();
  });

  it('không đính kèm được thì không có nút "+"; có thì menu chỉ có mục dùng được', () => {
    const { unmount } = view({ history: [USER_MESSAGE] });
    expect(screen.queryByRole('button', { name: 'Mở công cụ soạn tin' })).toBeNull();
    unmount();
    view({ history: [USER_MESSAGE], onAttachFiles: vi.fn() });
    fireEvent.click(screen.getByRole('button', { name: 'Mở công cụ soạn tin' }));
    expect(screen.getByRole('button', { name: 'Đính kèm' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'File của hội thoại' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Công cụ' })).toBeNull();
  });

  it('phần tạm khi stream render markdown như tin thật, con trỏ nằm cuối', () => {
    const { push } = streamingView(RUNNING);
    push({ seq: 0, delta: 'So lieu **on dinh**' });
    expect(within(draft()!).getByText('on dinh').tagName).toBe('STRONG');
    expect(screen.getByTestId('answer-cursor').previousElementSibling?.tagName).toBe('P');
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

describe('ConversationView — agent ghim khi mở hội thoại mới (Spec 040, lưu trên server)', () => {
  const OPTIONS = [
    { agent_id: 'sample-orchestrator', name: 'Điều phối mẫu', description: '' },
    { agent_id: 'stock-analyst', name: 'Phân tích số liệu kho', description: '' },
  ];
  const base = { conversation: null, agentOptions: OPTIONS };

  /** Server giả cho /agent-pins: giữ danh sách, PUT lưu đè; `failPut` = trả lỗi khi lưu. */
  function pinServer(initial: string[] = [], { failPut = false, maxPins = 5 } = {}) {
    let pins = [...initial];
    const stub = stubFetch((url, init) => {
      if (!url.includes('/agent-pins')) return undefined;
      if ((init?.method ?? 'GET') === 'PUT') {
        if (failPut) return errorResponse(403, 'forbidden', 'Không đủ quyền');
        pins = (JSON.parse(String(init?.body)) as { agent_ids: string[] }).agent_ids;
      }
      return jsonResponse({ agent_ids: pins, max_pins: maxPins });
    });
    return { stub, pins: () => pins };
  }

  /** Mở bộ chọn agent trong khung soạn; trả về danh sách option. */
  const openPicker = () => {
    fireEvent.click(screen.getByRole('button', { name: 'Agent đích' }));
    return screen.getByRole('listbox', { name: 'Agent đích' });
  };
  const optionNames = (list: HTMLElement) => within(list).getAllByRole('option').map((option) => option.textContent);

  it('bộ chọn agent nằm trong khung soạn; chọn agent gọi onChangeTargetAgent', async () => {
    pinServer();
    const onChangeTargetAgent = vi.fn();
    pinView({ ...base, targetAgentId: 'sample-orchestrator', onChangeTargetAgent });
    const trigger = screen.getByRole('button', { name: 'Agent đích' });
    expect(trigger).toHaveTextContent('Điều phối mẫu');
    expect(trigger.closest('form')).toBe(screen.getByRole('combobox', { name: 'Nhập yêu cầu gửi cho agent…' }).closest('form'));
    fireEvent.click(within(openPicker()).getByRole('option', { name: /Phân tích số liệu kho/ }));
    expect(onChangeTargetAgent).toHaveBeenCalledWith('stock-analyst');
    expect(screen.queryByRole('listbox')).toBeNull();
  });

  it('ghim/bỏ ghim ngay trên từng dòng → lưu lên server, agent ghim lên đầu danh sách', async () => {
    const server = pinServer();
    pinView({ ...base, targetAgentId: 'sample-orchestrator' });
    await waitFor(() => expect(server.stub.callsTo('/agent-pins')).toHaveLength(1));
    const list = openPicker();
    expect(optionNames(list)[0]).toMatch(/^Điều phối mẫu/);

    fireEvent.click(within(list).getByRole('button', { name: 'Ghim Phân tích số liệu kho lên đầu' }));
    await waitFor(() => expect(server.pins()).toEqual(['stock-analyst']));
    const [put] = server.stub.calls.filter((call) => call.method === 'PUT');
    expect(put.body).toEqual({ agent_ids: ['stock-analyst'] });
    expect(put.headers['Idempotency-Key']).toBeTruthy();
    expect(optionNames(list)[0]).toMatch(/^Phân tích số liệu kho/);
    expect(within(list).getByRole('button', { name: 'Bỏ ghim Phân tích số liệu kho' })).toHaveAttribute('aria-pressed', 'true');

    fireEvent.click(within(list).getByRole('button', { name: 'Bỏ ghim Phân tích số liệu kho' }));
    await waitFor(() => expect(server.pins()).toEqual([]));
    expect(optionNames(list)[0]).toMatch(/^Điều phối mẫu/);
  });

  it('đọc ghim từ server khi mở màn; đủ giới hạn thì nút ghim tắt và lý do ghi bằng chữ', async () => {
    pinServer(['stock-analyst'], { maxPins: 1 });
    pinView({ ...base, targetAgentId: 'sample-orchestrator' });
    const list = openPicker();
    await waitFor(() => expect(optionNames(list)[0]).toMatch(/^Phân tích số liệu kho/));
    expect(within(list).getByRole('button', { name: 'Ghim Điều phối mẫu lên đầu' })).toBeDisabled();
    expect(screen.getByText('Đã ghim tối đa 1 agent; bỏ ghim một agent để ghim agent khác')).toBeVisible();
  });

  it('lưu lỗi thì quay về danh sách của server và báo lỗi', async () => {
    const server = pinServer([], { failPut: true });
    pinView({ ...base, targetAgentId: 'stock-analyst' });
    await waitFor(() => expect(server.stub.callsTo('/agent-pins')).toHaveLength(1));
    fireEvent.click(within(openPicker()).getByRole('button', { name: 'Ghim Phân tích số liệu kho lên đầu' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Không lưu được danh sách ghim.');
    expect(screen.getByRole('button', { name: 'Ghim Phân tích số liệu kho lên đầu' })).toHaveAttribute('aria-pressed', 'false');
  });

  it('hội thoại đã có không hiện bộ chọn agent', async () => {
    const server = pinServer(['stock-analyst']);
    pinView({ agentOptions: OPTIONS });
    await waitFor(() => expect(server.stub.callsTo('/agent-pins').length).toBeGreaterThan(0));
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

  it('request của viewer đang chạy: nút Tạm dừng thay nút gửi; có chữ thì vẫn gửi được (xếp hàng)', () => {
    const onPauseRequest = vi.fn();
    const onSendMessage = vi.fn();
    view({ ...RUNNING, onPauseRequest, onSendMessage });
    expect(screen.queryByRole('button', { name: 'Gửi' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Tạm dừng' }));
    expect(onPauseRequest).toHaveBeenCalledWith(REQUEST);

    fireEvent.change(composer(), { target: { value: 'tin tiếp theo' } });
    expect(screen.getByRole('button', { name: 'Tạm dừng' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Gửi' }));
    expect(onSendMessage).toHaveBeenCalledWith('tin tiếp theo');
  });

  it('không có gì đang chạy, hoặc request của người khác: giữ nút gửi, Esc không làm gì', () => {
    const onPauseRequest = vi.fn();
    const { update } = view({ history: [USER_MESSAGE, FINAL_MESSAGE], requests: [{ ...REQUEST, status: 'finished' }],
      runs: { 'run-1': run({ status: 'succeeded' }) }, onPauseRequest });
    expect(screen.queryByRole('button', { name: 'Tạm dừng' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Gửi' })).toBeInTheDocument();
    fireEvent.keyDown(composer(), { key: 'Escape' });
    update({ ...RUNNING, requests: [{ ...REQUEST, requester_id: 'user-khac' }], onPauseRequest });
    expect(screen.queryByRole('button', { name: 'Tạm dừng' })).toBeNull();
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

  it('đang dừng: báo "Đang dừng…", nút tạm dừng khóa, không gửi được', () => {
    const onPauseRequest = vi.fn();
    view({ ...RUNNING, requests: [{ ...REQUEST, pause_state: 'pausing' }], onPauseRequest });
    expect(screen.getByText(/^Đang dừng…/)).toBeInTheDocument();
    const button = screen.getByRole('button', { name: /^Đang dừng…/ });
    expect(button).toBeDisabled();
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
    expect(screen.getByRole('button', { name: 'Tạm dừng' })).toBeInTheDocument();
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

  it('mọi mục theo thứ tự thời gian: tin giao việc < thẻ kế hoạch < dòng tóm tắt (gồm câu tiến độ) < câu trả lời; request sau nằm dưới', async () => {
    stubFetch((url) => (url.includes('/runs/run-1/plan') ? jsonResponse(PLAN_VIEW) : undefined));
    view({ history: [user, progress1, planMessage, progress2, queuedUser, final], requests: [REQUEST, REQUEST_2],
      runs: { 'run-1': done } });
    const card = await screen.findByRole('region', { name: 'Kế hoạch: Rà soát' });
    const block = screen.getByRole('region', { name: 'Hoạt động của Điều phối mẫu' });
    const answer = screen.getByRole('article', { name: 'Tin nhắn từ Điều phối mẫu' });
    expect(order(screen.getByText('Xin chao'), card, block, answer, screen.getByText('Yeu cau thu hai'))).toBe(true);
    // Một dòng tóm tắt cho lượt đã xong (gộp cả "… đã xử lý xong"), không ghim đầu; câu tiến độ không đứng riêng.
    expect(screen.getAllByRole('region', { name: /^Hoạt động của / })).toHaveLength(1);
    expect(screen.queryByTestId('progress-note')).toBeNull();
    expect(within(block).getByTestId('activity-title')).toHaveTextContent(/^Xong · 6m 00s$/);
    expect(screen.queryByText(/đã xử lý xong/)).toBeNull();
    expect(screen.queryByText(/đề xuất kế hoạch/)).toBeNull();
  });

  it('Claude Code: một dòng tóm tắt mỗi lượt — đang chạy hiện câu tiến độ mới nhất + số bước; thu gọn mặc định, bấm mở từng câu', async () => {
    const step = (n: number, status: 'ok' | 'running') => ({ step_id: `run-1:tool:${n}`, run_id: 'run-1', agent_ref: AGENT,
      kind: 'tool_call', status, step_no: n, tool_id: 'fleet.rows', activity_label: 'đọc bảng đội xe', outcome_kind: null,
      reasoning_requested: false, reasoning_summary: null, started_at: at(1), finished_at: status === 'ok' ? at(2) : null });
    stubFetch((url) => (url.includes('/runs/run-1/activity') ? jsonResponse({ run_id: 'run-1', root_run_id: 'run-1',
      items: [step(1, 'ok'), step(2, 'ok'), step(3, 'running')] }) : undefined));
    const progress3 = message({ message_id: 'msg:run-1:progress:5', author_ref: AGENT, kind: 'progress', sequence: 5,
      run_id: 'run-1', created_at: at(5), text: 'Đã tìm thấy 3 xe hết đăng kiểm.' });
    view({ history: [user, progress1, progress2, progress3], requests: [REQUEST], runs: { 'run-1': run() } });
    const summary = screen.getByTestId('activity-summary');
    expect(summary).toHaveAttribute('aria-expanded', 'false');
    expect(summary).toHaveAttribute('data-tone', 'working');
    // Câu mới nhất (tên hiển thị thay id) + số bước của chính agent gốc, sống theo dòng hoạt động.
    await waitFor(() => expect(summary).toHaveTextContent('đang làm · 3 bước · Đã tìm thấy 3 xe hết đăng kiểm.'));
    expect(screen.queryByText('Đang giao song song cho Phân tích mẫu.')).toBeNull();
    expect(screen.queryByTestId('progress-note')).toBeNull();
    fireEvent.click(summary);
    expect(summary).toHaveAttribute('aria-expanded', 'true');
    const notes = screen.getAllByTestId('activity-note');
    expect(notes.map((note) => note.textContent)).toEqual([
      '⎿Đang giao song song cho Phân tích mẫu.', '⎿Phân tích mẫu xong: số liệu giảm.', '⎿Đã tìm thấy 3 xe hết đăng kiểm.']);
    expect(screen.getByRole('list', { name: 'Các câu tiến độ của Điều phối mẫu' })).toBeInTheDocument();
    expect(screen.queryByTestId('answer-actions')).toBeNull();
  });

  it('U-05: lượt xong không có dòng "… đã xử lý xong" riêng — dòng tóm tắt thành "✓ <agent> · Xong · N bước · thời lượng"', async () => {
    const item = (n: number) => ({ step_id: `run-1:tool:${n}`, run_id: 'run-1', agent_ref: AGENT, kind: 'tool_call',
      status: 'ok', step_no: n, tool_id: 'fleet.rows', outcome_kind: null, reasoning_requested: false,
      reasoning_summary: null, started_at: at(1), finished_at: at(2) });
    stubFetch((url) => (url.includes('/runs/run-1/activity') ? jsonResponse({ run_id: 'run-1', root_run_id: 'run-1',
      items: [item(1), item(2)] }) : undefined));
    view({ history: [user, progress1, final], requests: [{ ...REQUEST, status: 'finished' } as RequestView],
      runs: { 'run-1': run({ run_id: 'run-1', status: 'succeeded' }) } });
    const summary = screen.getByTestId('activity-summary');
    await waitFor(() => expect(summary).toHaveTextContent(/^✓Xong · 2 bước · 6m 00s$/));
    expect(screen.getAllByTestId('activity-summary')).toHaveLength(1);
    expect(screen.queryByText(/đã xử lý xong|đã làm việc với/)).toBeNull();
  });

  it('câu trả lời là summary markdown đầy đủ; observation/giả thuyết/giới hạn chỉ trong "Chi tiết & nguồn"', () => {
    view({ history: [user, final], requests: [REQUEST], runs: { 'run-1': run({ status: 'succeeded' }) } });
    const answer = screen.getByRole('article', { name: 'Tin nhắn từ Điều phối mẫu' });
    expect(within(answer).getByRole('heading', { name: 'Kết luận' })).toBeInTheDocument();
    expect(answer).toHaveTextContent('Ca sáng: thiếu 16 xe');
    expect(answer).not.toHaveTextContent('Số xe sẵn sàng 06:00 là 100/136');
    expect(answer).not.toHaveTextContent('Chưa có dữ liệu ca đêm');
    fireEvent.click(within(answer).getByRole('button', { name: 'Chi tiết & nguồn' }));
    const body = within(answer).getByTestId('details-body');
    expect(within(body).getByRole('region', { name: 'Quan sát' })).toHaveTextContent('Số xe sẵn sàng 06:00 là 100/136');
    expect(within(body).getByRole('region', { name: 'Giả thuyết' })).toHaveTextContent('Cần xác minh: Xưởng kiểm tra');
    expect(within(body).getByRole('region', { name: 'Giới hạn' })).toHaveTextContent('Chưa có dữ liệu ca đêm');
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
    expect(screen.getByTestId('asked-by')).toHaveTextContent('đã được bạn duyệt');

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
    const blocks = screen.getAllByRole('region', { name: 'Hoạt động của Điều phối mẫu' });
    expect(blocks).toHaveLength(2);
    // Spec 055: mỗi việc là dòng việc tại lúc giao, khối của mỗi đoạn đứng ngay dưới.
    const [lineA, lineB] = screen.getAllByTestId('task-line');
    expect(lineA).toHaveTextContent('Viec a');
    expect(lineB).toHaveTextContent('Viec b');
    // Dòng lượt đứng đầu lượt của nó, trên thẻ việc của lượt đó.
    expect(order(screen.getByText('Xin chao'), blocks[0], lineA, screen.getByText('Chi xem kho A thoi'), blocks[1], lineB))
      .toBe(true);
    // Khối của đoạn trước là tóm tắt tĩnh (đã kết thúc) — phản hồi #13: không còn "đã làm đến đây".
    expect(within(blocks[0]).getByTestId('activity-title')).toHaveTextContent('đã nhận chỉ dẫn mới');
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

  it('phản hồi #20: màu người yêu cầu là thanh trái 4px trên câu trả lời + dòng "trả lời @<Người>"; không còn viền bao cả yêu cầu', () => {
    stubFetch(() => undefined);
    view({ conversation: roomConversation, room: ROOM, history: [mine, theirs, answerMine],
      requests: [{ ...REQUEST, status: 'finished' } as RequestView, otherRequest],
      runs: { 'run-1': run({ status: 'succeeded' }), 'run-2': run({ run_id: 'run-2' }) } });
    expect(screen.queryByTestId('requester-rail')).toBeNull();
    expect(answers()).toHaveLength(1);
    const [answer] = answers();
    expect(answer).toHaveClass('answer-bar');
    expect(answer).toHaveAttribute('data-requester', MANAGER);
    expect(answer.style.getPropertyValue('--person-hue')).toBe(MANAGER_HUE);
    const replyTo = within(answer).getByTestId('reply-to-requester');
    expect(replyTo).toHaveTextContent('trả lời @Trưởng vận hành kho');
    expect(within(replyTo).getByTestId('mention').style.getPropertyValue('--mention-hue')).toBe(MANAGER_HUE);
    expect(answer).toHaveTextContent('Tra loi cho toi');
    // Tin của người (không phải câu trả lời) không có thanh; avatar người theo màu thành viên.
    const theirRow = screen.getByRole('article', { name: `Tin nhắn từ ${OTHER}` });
    expect(within(theirRow).queryByTestId('requester-answer')).toBeNull();
    expect(within(theirRow).getByTestId('person-avatar').style.getPropertyValue('--person-hue')).toBe(OTHER_HUE);
    // Chấm màu trên avatar đầu hàng của agent đang làm cho người kia (request active); câu trả lời liền sau cùng agent
    // trong 5 phút không lặp đầu hàng.
    expect(screen.getAllByTestId('requester-badge')[0]).toHaveAttribute('title', OTHER);
    const agentRow = screen.getByRole('article', { name: 'Tin nhắn từ Điều phối mẫu' });
    expect(within(agentRow).queryByTestId('message-head')).toBeNull();
  });

  it('phản hồi #19: "Lọc theo người" là popover có chấm màu thật của từng người và ẩn việc người khác', () => {
    stubFetch(() => undefined);
    view({ conversation: roomConversation, room: ROOM, history: [mine, theirs, answerMine],
      requests: [{ ...REQUEST, status: 'finished' } as RequestView, otherRequest],
      runs: { 'run-1': run({ status: 'succeeded' }), 'run-2': run({ run_id: 'run-2' }) } });
    const filter = screen.getByTestId('requester-filter');
    expect(filter.querySelector('select')).toBeNull();
    fireEvent.click(within(filter).getByRole('button', { name: 'Lọc theo người' }));
    const options = within(screen.getByRole('listbox')).getAllByRole('option');
    expect(options.map((option) => [option.textContent,
      option.querySelector('[data-testid="requester-swatch"]')?.getAttribute('data-hue') ?? null])).toEqual([
      ['Mọi người', null], ['Trưởng vận hành kho', MANAGER_HUE], [OTHER, OTHER_HUE]]);
    fireEvent.click(options[1]);
    expect(within(filter).getByTestId('requester-swatch')).toHaveAttribute('data-requester', MANAGER);
    expect(screen.getByText('Cau hoi cua toi')).toBeInTheDocument();
    expect(screen.queryByText('Cau hoi cua nguoi khac')).toBeNull();
    fireEvent.click(within(filter).getByRole('button', { name: 'Lọc theo người' }));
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
    // Câu hỏi không phải câu trả lời: không có thanh màu.
    expect(answers()).toHaveLength(0);
  });

  it('phản hồi #15: menu "@" — agent chính đầu tiên, rồi agent khác, rồi người; tiêu đề riêng; mô tả thay cho id', () => {
    view({ conversation: roomConversation, room: ROOM, agentOptions: [
      { agent_id: 'stock-analyst', name: 'Phân tích mẫu', description: 'Phân tích số liệu kho' },
      { agent_id: AGENT, name: 'Điều phối mẫu', description: 'Điều phối công việc' },
    ], currentPersona: DEV_PERSONAS[OTHER] ?? { ...DEV_PERSONAS[MANAGER], id: OTHER } });
    const composer = screen.getByRole('combobox', { name: 'Nhắn #Phòng mẫu — gõ @ để gọi agent hoặc người' });
    fireEvent.change(composer, { target: { value: '@' } });
    const list = screen.getByRole('listbox', { name: 'Nhắc agent' });
    expect(within(list).getAllByRole('option').map((option) => option.getAttribute('data-ref'))).toEqual([
      `agent:${AGENT}`, 'agent:stock-analyst', `user:${MANAGER}`]);
    expect(within(list).getByText('Agent')).toBeInTheDocument();
    expect(within(list).getByText('Người')).toBeInTheDocument();
    const lead = within(list).getAllByRole('option')[0];
    expect(lead).toHaveTextContent('Điều phối mẫuchínhĐiều phối công việc');
    expect(lead).not.toHaveTextContent(AGENT);
    expect(within(list).getAllByRole('option')[2]).toHaveTextContent('Trưởng vận hành khoQuản lý kho');
    expect(screen.getByText('Nhắc agent để giao việc, nhắc người để báo cho họ')).toBeInTheDocument();
  });

  it('phản hồi #3: thẻ giao việc đã duyệt hiện "Đang chờ <người> nhận" (đồng hồ tĩnh); câu "Đã chuyển việc…" trùng thì ẩn', () => {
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
    expect(status).toHaveTextContent(`Đang chờ ${OTHER} nhận`);
    expect(status.querySelector('svg')).not.toBeNull();
    expect(document.querySelector('.spin, .animate-spin')).toBeNull();
    expect(status).toHaveTextContent(`Đã gửi cho ${OTHER}`);
    expect(screen.getByTestId('auto-approval-note')).toHaveTextContent('Tự duyệt theo quy tắc của bạn');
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
    expect(within(screen.getByTestId('auto-approval-note')).getByTestId('effect-outcome')).toHaveTextContent('Đã thực hiện');
    unmount();
    view({ conversation: roomConversation, room: ROOM, history: [mine, autoNote],
      requests: [{ ...REQUEST, status: 'finished' } as RequestView], runs: { 'run-1': run({ status: 'succeeded' }) },
      tasks: [task({ task_id: 't-2', source_run_id: 'run-1', assignee_ref: OTHER, status: 'in_progress' })] });
    expect(within(screen.getByTestId('auto-approval-note')).getByTestId('handoff-status'))
      .toHaveTextContent(`${OTHER} đã nhận việc`);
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
