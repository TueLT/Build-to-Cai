import { fireEvent, render, renderHook, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { MANAGER } from '../../test/fixtures';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';
import { MemoryRouter } from 'react-router-dom';
import { DEV_PERSONAS } from '../../api/identities';
import { TicketsView, ticketNumber, useTicketAccess } from './TicketsView';
import { Sidebar } from './Sidebar';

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
        created_by: 'user-sample-director', created_by_name: 'Giám đốc mẫu', source_org_id: 'org-sample-lop-a',
        source_org_name: 'Lớp A' }] : [];
      return jsonResponse({ items: [SUMMARY, ...others], can_create: !manage, can_manage: manage,
        area_options: manage ? [] : [{ area: 'agent:sample-orchestrator', label: 'Điều phối mẫu' }] });
    }
    return undefined;
  };
}

afterEach(() => vi.unstubAllGlobals());

describe('TicketsView (Spec 065 §7)', () => {
  it('người gửi: thấy ticket của mình, trích đoạn, bình luận "qua <agent>", bình luận được, không đổi được trạng thái', async () => {
    const stub = stubFetch(handler());
    const onSelect = vi.fn();
    const { rerender } = render(<TicketsView devUser={MANAGER} selected={null} onSelect={onSelect} />);
    const list = await screen.findByRole('list', { name: 'Danh sách ticket' });
    expect(within(list).getAllByRole('button')).toHaveLength(1);
    expect(list).toHaveTextContent('A01 trả lời sai giờ ca sáng');
    expect(list).toHaveTextContent('Mới');
    // Chưa chọn ticket: cột chi tiết hướng dẫn chọn, không để trống.
    expect(screen.getByTestId('ticket-detail-empty')).toHaveTextContent('Chọn một ticket ở danh sách');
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
    expect(within(detail).queryByRole('button', { name: /^Trạng\ thái(: |$)/ })).not.toBeInTheDocument();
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
    fireEvent.click(within(dialog).getByRole('button', { name: /^Loại(: |$)/ }));
    fireEvent.click(within(dialog).getByRole('option', { name: 'Cần khả năng mới' }));
    fireEvent.click(within(dialog).getByRole('button', { name: /^Khu\ vực\ \(không\ bắt\ buộc\)(: |$)/ }));
    fireEvent.click(within(dialog).getByRole('option', { name: 'Điều phối mẫu' }));
    fireEvent.change(within(dialog).getByLabelText('Mô tả'), { target: { value: 'Cần báo cáo tồn kho theo tuần.' } });
    fireEvent.click(send);
    await waitFor(() => expect(onSelect).toHaveBeenCalledWith(4));
    const [call] = stub.callsTo('/api/v1/tickets').filter((item) => item.method === 'POST');
    expect(call.body).toEqual({ title: 'Thiếu báo cáo tuần', type: 'new_capability', area: 'agent:sample-orchestrator',
      description: 'Cần báo cáo tồn kho theo tuần.' });
  });

  it('người xử lý (ticket.manage): thấy mọi ticket kèm người gửi và space gửi, đổi trạng thái gửi PUT', async () => {
    const stub = stubFetch(handler({ manage: true }));
    render(<TicketsView devUser={ADMIN} selected={3} onSelect={vi.fn()} />);
    const list = await screen.findByRole('list', { name: 'Danh sách ticket' });
    expect(within(list).getAllByRole('button')).toHaveLength(2);
    expect(list).toHaveTextContent('Giám đốc mẫu');
    expect(list).toHaveTextContent('Từ space Lớp A'); // Spec 087 §9: ticket gửi từ space
    expect(screen.queryByRole('button', { name: 'Tạo ticket' })).not.toBeInTheDocument();
    const detail = await screen.findByTestId('ticket-detail');
    const select = await within(detail).findByRole('button', { name: /^Trạng\ thái(: |$)/ });
    const save = within(detail).getByRole('button', { name: 'Đổi trạng thái' });
    expect(save).toBeDisabled();
    fireEvent.click(select);
    fireEvent.click(within(detail).getByRole('option', { name: 'Đang xử lý' }));
    fireEvent.click(save);
    await waitFor(() => expect(stub.callsTo('/api/v1/tickets/3/status')).toHaveLength(1));
    expect(stub.callsTo('/api/v1/tickets/3/status')[0].body).toEqual({ status: 'in_progress' });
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
      currentPage: 'workspace' as const, onSelectPage: vi.fn(), currentPersona: DEV_PERSONAS[MANAGER],
      onLogout: vi.fn(), pendingTaskCount: 0, agents: [], conversations: [],
      conversationsLoading: false, conversationsError: null, onReloadConversations: vi.fn(), onNewConversation: vi.fn(),
      onSelectConversation: vi.fn(), isMobileOpen: false, onCloseMobile: vi.fn(), onToggleSidebar: vi.fn(),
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
