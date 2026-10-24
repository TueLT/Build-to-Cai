import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Message, RequestView, RoomView, RunView } from '../../api/client';
import { DEV_PERSONAS } from '../../api/identities';
import { MANAGER, REVIEWER, WithDirectory } from '../../test/fixtures';
import { ConversationView } from './ConversationView';
import { PrivateAnswerNote, RoomBar, SidebarRooms, memberTone, roomConversation } from './RoomParts';

/** Dữ liệu tổng hợp (Spec 055 slice 4): phòng mẫu với quản lý + chuyên viên rà soát, hai agent mẫu. */
const AGENT = 'sample-orchestrator';
const ROOM: RoomView = {
  room_id: 'phong-kho', name: 'Phòng vận hành kho', lead_agent_id: AGENT, agent_ids: [AGENT, 'stock-analyst'],
  role_ids: ['ops-manager', 'reviewer'], conversation_id: 'conv-room',
  members: [
    { principal_id: MANAGER, display_name: 'Trưởng vận hành kho', position: 'Quản lý', color_index: 0 },
    { principal_id: REVIEWER, display_name: 'Chuyên viên rà soát 1', position: 'Rà soát', color_index: 3 },
  ],
};

function message(overrides: Partial<Message> & Pick<Message, 'message_id'>): Message {
  return {
    conversation_id: 'conv-room', author_ref: AGENT, text: 'FIXTURE', created_at: '2026-10-04T00:00:00Z', sequence: 2,
    source_refs: [], request_id: 'req-1', run_id: 'run-1', ...overrides,
  } as Message;
}

function run(overrides: Partial<RunView> = {}): RunView {
  return {
    run_id: 'run-1', status: 'running', wait_reason: null, wait_id: null, wait_revision: null, proposal_id: null,
    agent_ref: AGENT, child_refs: [], output_refs: [], version: 1, has_debate: false, ...overrides,
  } as RunView;
}

const REQUEST = {
  request_id: 'req-1', conversation_id: 'conv-room', requester_id: MANAGER, status: 'active', target_agent_id: AGENT,
  enqueue_sequence: 1, version: 1, run_id: 'run-1',
} as RequestView;
const USER_MESSAGE = message({ message_id: 'msg-user', author_ref: MANAGER, text: 'FIXTURE hỏi', sequence: 1, run_id: null });

type Props = React.ComponentProps<typeof ConversationView>;

function roomView(overrides: Partial<Props>, viewer = MANAGER) {
  const props: Props = {
    conversation: roomConversation(ROOM, 'conv-room'), targetAgentId: AGENT,
    history: [], outbox: [], requests: [], runs: {}, sending: false, replyPending: false, error: null, polling: false,
    pollExhausted: false, onResumePolling: vi.fn(), onSendMessage: vi.fn(), onOpenApproval: vi.fn(), onReply: vi.fn(),
    currentPersona: DEV_PERSONAS[viewer], room: ROOM, onShareMessage: vi.fn(async () => {}), ...overrides,
  };
  render(<WithDirectory><ConversationView {...props} /></WithDirectory>);
  return props;
}

afterEach(() => {
  try { window.localStorage.clear(); } catch { /* jsdom luôn có storage */ }
});

describe('RoomParts — sidebar và đầu phòng', () => {
  it('mục "Phòng" liệt kê phòng kèm số người/agent; bấm mở đúng phòng; không có phòng thì không hiện', () => {
    const onOpenRoom = vi.fn();
    const { rerender } = render(<WithDirectory><SidebarRooms rooms={[ROOM]} activeConversationId="conv-room"
      onOpenRoom={onOpenRoom} /></WithDirectory>);
    const section = screen.getByRole('region', { name: 'Phòng' });
    const button = within(section).getByRole('button', { name: /Phòng vận hành kho/ });
    expect(button).toHaveAttribute('aria-current', 'page');
    expect(button).toHaveTextContent('2 người · 2 agent');
    fireEvent.click(button);
    expect(onOpenRoom).toHaveBeenCalledWith(ROOM);
    rerender(<WithDirectory><SidebarRooms rooms={[]} onOpenRoom={onOpenRoom} /></WithDirectory>);
    expect(screen.queryByTestId('sidebar-rooms')).toBeNull();
  });

  it('bấm tiêu đề "Phòng" để thu/mở danh sách (không mũi tên); thanh thu gọn (forceOpen) luôn hiện', () => {
    const { rerender } = render(<WithDirectory><SidebarRooms rooms={[ROOM]} onOpenRoom={vi.fn()} /></WithDirectory>);
    const header = screen.getByRole('button', { name: 'Phòng' });
    expect(header).toHaveAttribute('aria-expanded', 'true');
    expect(header.querySelector('svg')).toBeNull();
    fireEvent.click(header);
    expect(header).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByRole('button', { name: /Phòng vận hành kho/ })).toBeNull();
    rerender(<WithDirectory><SidebarRooms rooms={[ROOM]} onOpenRoom={vi.fn()} forceOpen /></WithDirectory>);
    expect(screen.getByRole('button', { name: /Phòng vận hành kho/ })).toBeInTheDocument();
    // Ra khỏi thanh thu gọn: trở lại đúng trạng thái người dùng đã chọn (đang đóng).
    rerender(<WithDirectory><SidebarRooms rooms={[ROOM]} onOpenRoom={vi.fn()} /></WithDirectory>);
    expect(header).toHaveAttribute('aria-expanded', 'false');
  });

  it('phản hồi #18: nhóm ảnh thành viên kèm số (người + agent) bấm ra bảng thành viên — người có vai trò và màu, agent có mô tả', () => {
    render(<WithDirectory><RoomBar room={ROOM} viewer={MANAGER} running={[]} /></WithDirectory>);
    const pile = screen.getByTestId('room-members');
    expect(pile).toHaveAccessibleName('Thành viên (4)');
    fireEvent.click(pile);
    const members = screen.getByRole('list', { name: 'Thành viên phòng' });
    within(members).getByRole('listitem', { name: 'Trưởng vận hành kho (bạn)' });
    const reviewer = within(members).getByRole('listitem', { name: 'Chuyên viên rà soát 1' });
    // Avatar người theo màu thành viên (color_index 3).
    expect(within(reviewer).getByTestId('person-avatar').style.getPropertyValue('--person-hue')).toBe(String(memberTone(3).hue));
    const agents = screen.getByRole('list', { name: 'Agent của phòng' });
    const lead = within(agents).getAllByRole('listitem')[0];
    expect(lead).toHaveAttribute('aria-label', 'Điều phối mẫu (agent chính)');
    // Hiện tên, không hiện id.
    expect(lead).toHaveTextContent('Điều phối mẫu');
    expect(screen.getByRole('dialog', { name: 'Thành viên (4)' })).not.toHaveTextContent('sample-orchestrator');
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('"Việc đang chạy · N" mở danh sách việc đang chạy; bấm một việc thì mở nó', () => {
    const onOpen = vi.fn();
    render(<WithDirectory><RoomBar room={ROOM} viewer={MANAGER} running={[
      { key: 'a', agentRef: 'stock-analyst', title: 'Đọc tồn kho', status: 'đang làm', onOpen },
    ]} /></WithDirectory>);
    fireEvent.click(screen.getByTestId('room-running'));
    const list = screen.getByRole('list', { name: 'Việc đang chạy trong phòng' });
    fireEvent.click(within(list).getByRole('button', { name: /Đọc tồn kho/ }));
    expect(onOpen).toHaveBeenCalled();
    expect(screen.getByTestId('room-running')).toHaveAccessibleName('Việc đang chạy · 1');
  });

  it('phòng chưa tải xong (chưa có `room`): header phòng đang tải, không rơi về header hội thoại riêng', () => {
    roomView({ room: undefined, history: [USER_MESSAGE], requests: [REQUEST], runs: { 'run-1': run() } });
    expect(screen.queryByTestId('direct-header')).toBeNull();
    expect(screen.getByTestId('room-loading')).toHaveTextContent('Đang tải phòng…');
    expect(screen.getByRole('combobox', { name: 'Nhắn phòng — gõ @ để giao việc cho agent' }))
      .toHaveAttribute('placeholder', 'Nhập tin nhắn của bạn');
  });
});

describe('RoomParts — xem riêng trước (Q10.4)', () => {
  it('Chia sẻ với nhóm gọi share; Giữ riêng chỉ ẩn lời nhắc (nhớ trên máy này)', async () => {
    const onShare = vi.fn(async () => {});
    const own = message({ message_id: 'msg:run-1:final', visibility: 'private' });
    const { unmount } = render(<PrivateAnswerNote message={own} onShare={onShare} />);
    // Chia sẻ cho người không đọc được nguồn là tiết lộ nội dung: hỏi xác nhận, hủy thì không gọi API.
    fireEvent.click(screen.getByRole('button', { name: 'Chia sẻ với nhóm' }));
    expect(screen.getByTestId('private-answer')).toHaveTextContent('không đọc được nguồn của câu trả lời này');
    expect(onShare).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Hủy' }));
    expect(screen.getByRole('button', { name: 'Chia sẻ với nhóm' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Chia sẻ với nhóm' }));
    fireEvent.click(screen.getByRole('button', { name: 'Vẫn chia sẻ' }));
    await waitFor(() => expect(onShare).toHaveBeenCalledWith('msg:run-1:final'));
    fireEvent.click(screen.getByRole('button', { name: 'Giữ riêng' }));
    expect(screen.getByTestId('private-answer')).toHaveTextContent('Đã giữ riêng');
    unmount();
    render(<PrivateAnswerNote message={own} onShare={onShare} />);
    expect(screen.queryByRole('button', { name: 'Chia sẻ với nhóm' })).toBeNull();
  });

  it('trong phòng: requester thấy thẻ xem riêng; người khác chỉ thấy dòng "đã trả lời riêng"', () => {
    const own = message({ message_id: 'msg:run-1:final', kind: 'result', visibility: 'private', text: 'FIXTURE riêng' });
    roomView({ history: [USER_MESSAGE, own] });
    // Không có thanh trên cùng (test): tên phòng đứng đầu khung chat.
    expect(screen.getByRole('heading', { name: 'Phòng vận hành kho' })).toBeInTheDocument();
    expect(screen.getByTestId('private-answer')).toBeInTheDocument();
  });

  it('sau khi chia sẻ: người thiếu quyền nguồn đọc được chữ, nguồn bị ẩn kèm dòng nói rõ ai chia sẻ', () => {
    const shared = message({ message_id: 'msg:run-1:final', kind: 'result', text: 'FIXTURE đã chia sẻ', source_refs: [],
      shared_by: MANAGER, sources_withheld: true });
    roomView({ history: [USER_MESSAGE, shared], requests: [REQUEST] }, REVIEWER);
    expect(screen.getByText('FIXTURE đã chia sẻ')).toBeInTheDocument();
    expect(screen.getByTestId('shared-sources-withheld')).toHaveTextContent('đã chia sẻ câu trả lời này cho cả phòng');
    expect(screen.queryByTestId('withheld-answer')).toBeNull();
    expect(screen.queryByTestId('private-answer')).toBeNull();
  });

  it('người khác: dòng gọn, không chữ gốc, không nút', () => {
    const hidden = message({ message_id: 'msg:run-1:final', kind: 'result', visibility: 'private', withheld: true,
      text: 'Điều phối mẫu đã trả lời riêng cho Trưởng vận hành kho.' });
    roomView({ history: [USER_MESSAGE, hidden], requests: [REQUEST] }, REVIEWER);
    expect(screen.getByTestId('withheld-answer')).toHaveTextContent('đã trả lời riêng cho Trưởng vận hành kho');
    expect(screen.queryByTestId('private-answer')).toBeNull();
  });

  it('Spec 140 §8e: chữ của dòng ẩn lấy từ catalog của web theo lý do (theo ngôn ngữ người xem), không từ server', () => {
    const hidden = message({ message_id: 'msg:run-1:final', kind: 'result', visibility: 'private', withheld: true,
      withheld_reason: 'private', requester_ref: MANAGER, text: 'SERVER TEXT' });
    roomView({ history: [USER_MESSAGE, hidden], requests: [REQUEST] }, REVIEWER);
    const block = screen.getByTestId('withheld-answer');
    expect(block).toHaveTextContent(/đã trả lời riêng cho .+\.$/);
    expect(block).not.toHaveTextContent('SERVER TEXT');
  });
});

describe('ConversationView — tin bị ẩn vì thiếu quyền nguồn, chờ quyền', () => {
  it('tin bị ẩn vì thiếu quyền: khối có khóa kèm "Gửi ticket xin quyền" điền sẵn', () => {
    const hidden = message({ message_id: 'msg:run-1:final', kind: 'result', withheld: true, withheld_reason: 'access',
      text: 'Nội dung này dựa trên nguồn bạn chưa có quyền đọc nên đang được ẩn.' });
    const onRequestAccessTicket = vi.fn();
    roomView({ history: [USER_MESSAGE, hidden], requests: [REQUEST], onRequestAccessTicket }, REVIEWER);
    const block = screen.getByTestId('withheld-answer');
    expect(block).toHaveAttribute('data-reason', 'access');
    expect(block).toHaveTextContent('Nhờ quản trị viên của tổ chức cấp quyền đọc nguồn đó để xem.');
    fireEvent.click(within(block).getByRole('button', { name: 'Gửi ticket xin quyền' }));
    expect(onRequestAccessTicket).toHaveBeenCalledWith(expect.objectContaining({ type: 'access' }));
  });
});

describe('ConversationView — phòng: người được hỏi, phiếu duyệt', () => {
  const QUESTION = message({ message_id: 'msg:run-1:wait:run-1:member:1:1', kind: 'question',
    text: 'FIXTURE kho-a đã kiểm chưa?' });
  const ASKING = run({ status: 'waiting_human', wait_reason: 'input', wait_id: 'run-1:member:1', wait_revision: 1,
    wait_addressee: REVIEWER });

  it('người được hỏi (không phải requester) trả lời được từ khung soạn', () => {
    const props = roomView({ history: [USER_MESSAGE, QUESTION], requests: [REQUEST], runs: { 'run-1': ASKING } }, REVIEWER);
    expect(screen.getByTestId('ask-card')).toHaveTextContent('Cần bạn trả lời');
    // Spec 062 (D10): phòng — khung soạn không tự thành câu trả lời; bấm "Trả lời" ở câu hỏi mới trả lời.
    expect(screen.queryByRole('combobox', { name: 'Trả lời câu hỏi của agent' })).toBeNull();
    fireEvent.click(within(screen.getByTestId('ask-card')).getByRole('button', { name: 'Trả lời' }));
    fireEvent.change(screen.getByRole('combobox', { name: 'Trả lời câu hỏi của agent' }), { target: { value: 'Đã kiểm' } });
    fireEvent.click(screen.getByRole('button', { name: 'Trả lời agent' }));
    expect(props.onReply).toHaveBeenCalledWith(ASKING, 'Đã kiểm');
  });

  it('requester thấy "Đang chờ <người> trả lời", trả lời thay hoặc bỏ chờ', () => {
    const props = roomView({ history: [USER_MESSAGE, QUESTION], requests: [REQUEST], runs: { 'run-1': ASKING } });
    expect(screen.getByTestId('ask-card')).toHaveTextContent('Đang chờ Chuyên viên rà soát 1 trả lời');
    fireEvent.click(within(screen.getByTestId('member-question-actions')).getByRole('button', { name: 'Bỏ chờ' }));
    expect(props.onReply).toHaveBeenCalledWith(ASKING, expect.stringContaining('Không có câu trả lời của Chuyên viên rà soát 1'));
  });

  it('thành viên khác: phiếu "Đang chờ <người duyệt> duyệt", không có nút duyệt', () => {
    const waiting = run({ status: 'waiting_human', wait_reason: 'approval', wait_id: 'prop-1', wait_revision: 1,
      proposal_id: 'prop-1' });
    const card = message({ message_id: 'msg:run-1:proposal:prop-1:1', kind: 'approval', text: 'FIXTURE đề xuất',
      approver_ref: MANAGER });
    roomView({ history: [USER_MESSAGE, card], requests: [REQUEST], runs: { 'run-1': waiting } }, REVIEWER);
    const ask = screen.getByTestId('ask-card');
    expect(ask).toHaveTextContent('Đang chờ Trưởng vận hành kho duyệt');
    expect(within(ask).queryByRole('button')).toBeNull();
  });
});
