import { fireEvent, render, renderHook, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { MANAGER } from '../../test/fixtures';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';
import { MemoryRouter } from 'react-router-dom';
import { DEV_PERSONAS } from '../../api/identities';
import { TicketsView, ticketNumber, useTicketAccess } from './TicketsView';
import { Sidebar } from './Sidebar';
import { AdminAssistantContext } from './adminAssistant';

/** Dữ liệu tổng hợp theo contract `/api/v1/tickets` (Spec 065); không phải dữ liệu thật. */
const ADMIN = 'user-sample-admin';
const T0 = '2026-10-11T08:00:00Z';

const SUMMARY = {
  ticket_id: 'tkt_1', number: 3, ref: 'T-3', title: 'A01 trả lời sai giờ ca sáng', type: 'wrong_answer', status: 'open',
  area: 'agent:sample-orchestrator', created_by: MANAGER, created_by_name: 'Quản lý mẫu', created_at: T0, updated_at: T0,
  resolved_version: null, last_comment: null,
};

const DETAIL = {
  ...SUMMARY, description: 'Ca sáng bắt đầu 7h nhưng agent trả lời 9h.', source: { conversation_id: 'conv_1', run_id: 'run_1' },
  excerpt: { question: 'Ca sáng mấy giờ?', answer: 'Ca sáng bắt đầu lúc 9h.', run_id: 'run_1', truncated: false,
    tools: [{ agent_id: 'sample-orchestrator', tool_id: 'metrics_query' }] },
  comments: [
    { comment_id: 'c1', author_id: ADMIN, author_name: 'Quản trị mẫu', via_agent_id: 'gsm-admin-assistant',
      via_agent_name: 'Admin assistant', kind: 'comment', text: 'Đã sửa skill, hỏi lại giúp nhé.', created_at: T0 },
    { comment_id: 'c2', author_id: ADMIN, author_name: 'Quản trị mẫu', via_agent_id: 'gsm-admin-assistant',
      via_agent_name: 'Admin assistant', kind: 'resolution', text: 'Đã xử lý ở Template v13', created_at: T0 },
    { comment_id: 'c3', author_id: ADMIN, author_name: 'Quản trị mẫu', via_agent_id: null, via_agent_name: null,
      kind: 'status', text: 'Đổi trạng thái: open → in_progress', created_at: T0 },
  ],
  can_manage: false, can_comment: true,
};

function handler(options: { manage?: boolean } = {}) {
  const manage = Boolean(options.manage);
  return (url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET';
    if (url.includes('/api/v1/tickets/3/comments') && method === 'POST') return jsonResponse({ ...DETAIL, can_manage: manage }, 201);
    if (url.includes('/api/v1/tickets/3/status') && method === 'PUT') {
      return jsonResponse({ ...DETAIL, status: JSON.parse(String(init?.body)).status, can_manage: true });
    }
    if (url.includes('/api/v1/tickets/3')) return jsonResponse({ ...DETAIL, can_manage: manage });
    if (url.endsWith('/api/v1/tickets') && method === 'POST') {
      return jsonResponse({ ...DETAIL, ...JSON.parse(String(init?.body)), number: 4, ref: 'T-4', ticket_id: 'tkt_4', excerpt: null }, 201);
    }
    if (url.includes('/api/v1/tickets/4')) return jsonResponse({ ...DETAIL, number: 4, ref: 'T-4', excerpt: null, comments: [] });
    if (url.includes('/api/v1/tickets')) {
      const others = manage ? [{ ...SUMMARY, ticket_id: 'tkt_2', number: 2, ref: 'T-2', title: 'Xin quyền xem A03', type: 'access',
        created_by: 'user-sample-director', created_by_name: 'Giám đốc mẫu',
        last_comment: { comment_id: 'c9', author_id: 'user-sample-director', author_name: 'Giám đốc mẫu', kind: 'comment', text: 'Cho em hỏi thêm', created_at: T0 } },
      { ...SUMMARY, ticket_id: 'tkt_1', number: 1, ref: 'T-1', title: 'Sai số liệu tồn kho', status: 'resolved', type: 'data' }] : [];
      return jsonResponse({ items: [SUMMARY, ...others], can_create: !manage, can_manage: manage,
        area_options: manage ? [] : [{ area: 'agent:sample-orchestrator', label: 'Điều phối mẫu' }] });
    }
    return undefined;
  };
}

afterEach(() => vi.unstubAllGlobals());

describe('TicketsView (Spec 065 §7)', () => {
  it('tìm kiếm có trễ nhập: gõ nhiều ký tự liền nhau chỉ gửi một yêu cầu với từ khóa cuối', async () => {
    const stub = stubFetch(handler());
    render(<TicketsView devUser={MANAGER} selected={null} onSelect={vi.fn()} />);
    await screen.findByRole('list', { name: 'Danh sách ticket' });
    const before = stub.callsTo('/api/v1/tickets').length;
    const search = screen.getByRole('searchbox', { name: 'Tìm theo tiêu đề, mô tả hoặc số (T-3)' });
    ['g', 'gi', 'gio'].forEach((value) => fireEvent.change(search, { target: { value } }));
    await waitFor(() => expect(stub.callsTo('/api/v1/tickets').some((call) => call.url.includes('q=gio'))).toBe(true));
    const withQuery = stub.callsTo('/api/v1/tickets').slice(before).filter((call) => call.url.includes('q='));
    expect(withQuery).toHaveLength(1);
  });

  it('danh sách dài hiện 25 ticket mỗi lần, có nút "Hiện thêm"', async () => {
    stubFetch((url: string) => {
      if (!url.includes('/api/v1/tickets')) return undefined;
      const items = Array.from({ length: 30 }, (_, index) => ({ ...SUMMARY, ticket_id: `tkt_${index}`, number: index + 1, ref: `T-${index + 1}`, title: `Ticket ${index + 1}` }));
      return jsonResponse({ items, can_create: false, can_manage: false, area_options: [] });
    });
    render(<TicketsView devUser={MANAGER} selected={null} onSelect={vi.fn()} />);
    const list = await screen.findByRole('list', { name: 'Danh sách ticket' });
    expect(within(list).getAllByRole('button')).toHaveLength(25);
    fireEvent.click(screen.getByRole('button', { name: 'Hiện thêm (25/30)' }));
    expect(within(list).getAllByRole('button')).toHaveLength(30);
    expect(screen.queryByRole('button', { name: /Hiện thêm/ })).not.toBeInTheDocument();
  });

  it('chưa có ticket nào: trạng thái rỗng có nút Tạo ticket cho người được tạo; có lọc mà không khớp thì báo khác', async () => {
    stubFetch((url: string) => (url.includes('/api/v1/tickets')
      ? jsonResponse({ items: [], can_create: true, can_manage: false, area_options: [] }) : undefined));
    render(<TicketsView devUser={MANAGER} selected={null} onSelect={vi.fn()} />);
    expect(await screen.findByText(/Mô tả vấn đề hoặc nhu cầu/)).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: 'Tạo ticket' })).toHaveLength(2);
    fireEvent.change(screen.getByRole('searchbox', { name: /Tìm theo/ }), { target: { value: 'zzz' } });
    expect(await screen.findByText('Không có ticket nào khớp bộ lọc.')).toBeInTheDocument();
  });

  it('có tiêu đề trang và danh sách (heading) cho trình đọc màn hình; màn hẹp có nút quay lại danh sách khi đang xem chi tiết', async () => {
    stubFetch(handler());
    const onSelect = vi.fn();
    render(<TicketsView devUser={MANAGER} selected={3} onSelect={onSelect} />);
    await screen.findByTestId('ticket-detail');
    expect(screen.getByRole('heading', { level: 2, name: 'Tickets' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 3, name: 'Danh sách ticket' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /← Danh sách ticket/ }));
    expect(onSelect).toHaveBeenCalledWith(null);
  });

  it('người gửi: thấy ticket của mình, trích đoạn, bình luận "qua <agent>", bình luận được, không đổi được trạng thái', async () => {
    const stub = stubFetch(handler());
    const onSelect = vi.fn();
    const { rerender } = render(<TicketsView devUser={MANAGER} selected={null} onSelect={onSelect} />);
    const list = await screen.findByRole('list', { name: 'Danh sách ticket' });
    expect(within(list).getAllByRole('button')).toHaveLength(1);
    expect(list).toHaveTextContent('T-3');
    expect(list).toHaveTextContent('Mới');
    fireEvent.click(within(list).getByRole('button'));
    expect(onSelect).toHaveBeenCalledWith(3);
    rerender(<TicketsView devUser={MANAGER} selected={3} onSelect={onSelect} />);
    const detail = await screen.findByTestId('ticket-detail');
    const excerpt = within(detail).getByTestId('ticket-excerpt');
    expect(excerpt).toHaveTextContent('Ca sáng mấy giờ?');
    expect(excerpt).toHaveTextContent('Ca sáng bắt đầu lúc 9h.');
    expect(excerpt).toHaveTextContent('metrics_query');
    const comments = within(detail).getByRole('list', { name: 'Bình luận' });
    expect(comments).toHaveTextContent('qua Admin assistant');
    expect(within(comments).getAllByRole('listitem')[1]).toHaveAttribute('data-kind', 'resolution');
    expect(within(detail).queryByRole('combobox', { name: 'Trạng thái' })).not.toBeInTheDocument();
    fireEvent.change(within(detail).getByRole('textbox', { name: 'Bình luận mới' }), { target: { value: 'Đã thử lại, đúng rồi.' } });
    fireEvent.click(within(detail).getByRole('button', { name: 'Gửi bình luận' }));
    await waitFor(() => expect(stub.callsTo('/api/v1/tickets/3/comments')).toHaveLength(1));
    const [call] = stub.callsTo('/api/v1/tickets/3/comments');
    expect(call.body).toEqual({ text: 'Đã thử lại, đúng rồi.' });
    expect(call.headers['Idempotency-Key']).toBeTruthy();
  });

  it('người gửi: "Tạo ticket" mở form (tiêu đề, loại, khu vực, mô tả) và gửi đúng body', async () => {
    const stub = stubFetch(handler());
    const onSelect = vi.fn();
    render(<TicketsView devUser={MANAGER} selected={null} onSelect={onSelect} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Tạo ticket' }));
    const dialog = await screen.findByRole('dialog');
    const send = within(dialog).getByRole('button', { name: 'Gửi ticket' });
    expect(send).toBeDisabled();
    fireEvent.change(within(dialog).getByLabelText('Tiêu đề'), { target: { value: 'Thiếu báo cáo tuần' } });
    fireEvent.change(within(dialog).getByLabelText('Loại'), { target: { value: 'new_capability' } });
    fireEvent.change(within(dialog).getByLabelText('Khu vực (không bắt buộc)'), { target: { value: 'agent:sample-orchestrator' } });
    fireEvent.change(within(dialog).getByLabelText('Mô tả'), { target: { value: 'Cần báo cáo tồn kho theo tuần.' } });
    fireEvent.click(send);
    await waitFor(() => expect(onSelect).toHaveBeenCalledWith(4));
    const [call] = stub.callsTo('/api/v1/tickets').filter((item) => item.method === 'POST');
    expect(call.body).toEqual({ title: 'Thiếu báo cáo tuần', type: 'new_capability', area: 'agent:sample-orchestrator',
      description: 'Cần báo cáo tồn kho theo tuần.' });
    expect(await screen.findByRole('status')).toHaveTextContent('Đã tạo T-4');
  });

  it('người xử lý (ticket.manage): tab trạng thái có số đếm, ticket chờ trả lời được đánh dấu, đổi trạng thái một cú bấm gửi PUT', async () => {
    const stub = stubFetch(handler({ manage: true }));
    render(<TicketsView devUser={ADMIN} selected={3} onSelect={vi.fn()} />);
    const list = await screen.findByRole('list', { name: 'Danh sách ticket' });
    // Mặc định "Đang mở": T-3 (chưa có bình luận) và T-2 (bình luận cuối của người gửi) đều đang chờ trả lời; T-1 đã xử lý nằm ở tab khác.
    expect(within(list).getAllByRole('button')).toHaveLength(2);
    expect(list).toHaveTextContent('Giám đốc mẫu');
    expect(within(list).getAllByText('Chờ trả lời')).toHaveLength(2);
    const filters = screen.getByRole('group', { name: 'Lọc ticket theo trạng thái' });
    expect(within(filters).getByRole('button', { name: /Đang mở\s*2/ })).toHaveAttribute('aria-pressed', 'true');
    expect(within(filters).getByRole('button', { name: /Đã xử lý\s*1/ })).toBeInTheDocument();
    expect(within(filters).getByRole('button', { name: /Tất cả\s*3/ })).toBeInTheDocument();
    fireEvent.click(within(filters).getByRole('button', { name: /Đã xử lý/ }));
    expect(within(screen.getByRole('list', { name: 'Danh sách ticket' })).getByText('Sai số liệu tồn kho')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Tạo ticket' })).not.toBeInTheDocument();

    const detail = await screen.findByTestId('ticket-detail');
    const status = within(detail).getByRole('group', { name: 'Trạng thái' });
    expect(within(status).getByRole('button', { name: 'Mới' })).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(within(status).getByRole('button', { name: 'Đang xử lý' }));
    await waitFor(() => expect(stub.callsTo('/api/v1/tickets/3/status')).toHaveLength(1));
    expect(stub.callsTo('/api/v1/tickets/3/status')[0].body).toEqual({ status: 'in_progress' });
  });

  it('người xử lý: nút "Nhờ <trợ lý> xử lý" gửi lời nhờ kèm mã ticket cho trợ lý; người gửi không có nút này', async () => {
    stubFetch(handler({ manage: true }));
    const ask = vi.fn();
    const { unmount } = render(
      <AdminAssistantContext.Provider value={{ agentId: 'a', name: 'Admin assistant', ask }}>
        <TicketsView devUser={ADMIN} selected={3} onSelect={vi.fn()} />
      </AdminAssistantContext.Provider>,
    );
    const detail = await screen.findByTestId('ticket-detail');
    fireEvent.click(within(detail).getByRole('button', { name: 'Nhờ Admin assistant xử lý' }));
    expect(ask).toHaveBeenCalledWith('Xem và xử lý ticket T-3.');
    unmount();
    vi.unstubAllGlobals();
    stubFetch(handler());
    render(
      <AdminAssistantContext.Provider value={{ agentId: 'a', name: 'Admin assistant', ask }}>
        <TicketsView devUser={MANAGER} selected={3} onSelect={vi.fn()} />
      </AdminAssistantContext.Provider>,
    );
    const mine = await screen.findByTestId('ticket-detail');
    expect(within(mine).queryByRole('button', { name: /Nhờ Admin assistant/ })).not.toBeInTheDocument();
  });

  it('người xử lý: "Từ chối" cần xác nhận lần hai; có thể hủy; nút sao chép mã ticket gửi cho trợ lý', async () => {
    const stub = stubFetch(handler({ manage: true }));
    const write = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText: write }, configurable: true });
    render(<TicketsView devUser={ADMIN} selected={3} onSelect={vi.fn()} />);
    const detail = await screen.findByTestId('ticket-detail');
    const status = within(detail).getByRole('group', { name: 'Trạng thái' });
    fireEvent.click(within(status).getByRole('button', { name: 'Từ chối' }));
    expect(stub.callsTo('/api/v1/tickets/3/status')).toHaveLength(0);
    expect(await within(detail).findByRole('alert')).toHaveTextContent('Từ chối ticket này?');
    fireEvent.click(within(detail).getByRole('button', { name: 'Hủy' }));
    expect(within(detail).queryByRole('alert')).not.toBeInTheDocument();
    fireEvent.click(within(status).getByRole('button', { name: 'Từ chối' }));
    fireEvent.click(await within(detail).findByRole('button', { name: 'Xác nhận từ chối' }));
    await waitFor(() => expect(stub.callsTo('/api/v1/tickets/3/status')).toHaveLength(1));
    expect(stub.callsTo('/api/v1/tickets/3/status')[0].body).toEqual({ status: 'rejected' });
    fireEvent.click(within(detail).getByRole('button', { name: 'Sao chép T-3' }));
    await waitFor(() => expect(write).toHaveBeenCalledWith('T-3'));
  });

  it('dòng thời gian: bình luận có người viết, đổi trạng thái / kết quả xử lý là dòng hệ thống; Ctrl+Enter gửi bình luận', async () => {
    const stub = stubFetch(handler());
    render(<TicketsView devUser={MANAGER} selected={3} onSelect={vi.fn()} />);
    const detail = await screen.findByTestId('ticket-detail');
    const items = within(within(detail).getByRole('list', { name: 'Bình luận' })).getAllByRole('listitem');
    expect(items[0]).toHaveAttribute('data-kind', 'comment');
    expect(items[1]).toHaveAttribute('data-kind', 'resolution');
    // Dòng đổi trạng thái do server sinh dùng mã (open → in_progress): hiện bằng nhãn đã dịch.
    expect(items[2]).toHaveTextContent('Đổi trạng thái: Mới → Đang xử lý');
    const box = within(detail).getByRole('textbox', { name: 'Bình luận mới' });
    fireEvent.change(box, { target: { value: 'Gửi bằng phím tắt' } });
    fireEvent.keyDown(box, { key: 'Enter', ctrlKey: true });
    await waitFor(() => expect(stub.callsTo('/api/v1/tickets/3/comments')).toHaveLength(1));
  });

  it('không có quyền ticket: mục điều hướng "Tickets" ẩn; có quyền thì hiện', async () => {
    stubFetch((url) => url.includes('/api/v1/tickets') ? errorResponse(403, 'forbidden', 'Không có quyền') : undefined);
    const denied = renderHook(() => useTicketAccess('user-sample-reviewer-1'));
    await waitFor(() => expect(denied.result.current).toBe(false));
    vi.unstubAllGlobals();
    stubFetch(handler());
    const allowed = renderHook(() => useTicketAccess(MANAGER));
    await waitFor(() => expect(allowed.result.current).toBe(true));
    const props = {
      currentPage: 'workspace' as const, onSelectPage: vi.fn(), currentPersona: DEV_PERSONAS[MANAGER], onSelectPersona: vi.fn(),
      onLogout: vi.fn(), personas: DEV_PERSONAS, pendingTaskCount: 0, agents: [], conversations: [],
      conversationsLoading: false, conversationsError: null, onReloadConversations: vi.fn(), onNewConversation: vi.fn(),
      onSelectConversation: vi.fn(), isMobileOpen: false, onCloseMobile: vi.fn(),
    };
    const { rerender } = render(<MemoryRouter><Sidebar {...props} /></MemoryRouter>);
    expect(screen.queryByRole('button', { name: 'Tickets' })).not.toBeInTheDocument();
    rerender(<MemoryRouter><Sidebar {...props} showTickets /></MemoryRouter>);
    expect(screen.getByRole('button', { name: 'Tickets' })).toBeInTheDocument();
  });

  it('target_ref của thông báo ticket là T-n', () => {
    expect(ticketNumber('T-12')).toBe(12);
    expect(ticketNumber('t-3')).toBe(3);
    expect(ticketNumber('conv_1')).toBeNull();
  });
});
