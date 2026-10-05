import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { MembersView, orgChartNodes } from './MembersView';
import { MANAGER, MEMBERS, REVIEWER, WithDirectory } from '../../test/fixtures';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';

const TEMPLATE = {
  template_id: '_sample', org_id: 'org-sample', name: 'Template mẫu', description: 'Mô tả mẫu', digest: 'd', version: 3,
  investigate_gate: false,
  roles: [{ role_id: 'reviewer', title: 'Chuyên viên rà soát', responsibilities: 'Rà soát', reports_to: 'ops-manager' }],
  agents: [{ member_id: 'sample-orchestrator', display_name: 'Điều phối mẫu', position: 'Điều phối', supervisor_role: 'ops-manager',
    delegate_ids: ['stock-analyst'], details: null }],
  corpora: [{ corpus_id: 'stock-policy', description: 'Quy định mẫu', strategy: 'full_context', requires_approval: false }],
  effects: [{ effect_type: 'assign_task', description: 'Giao rà soát', recipient_role: 'reviewer', requires_approval: true }],
  tools: [
    { tool_id: 'read_metrics', description: 'Đọc số liệu kho', connector: 'fixture_file', remote_tool: null, risk_tier: 'R', builtin: true },
    { tool_id: 'ticket_lookup', description: 'Tra ticket', connector: 'mcp', remote_tool: 'lookup_ticket', risk_tier: 'RX', builtin: false,
      connector_id: 'google-workspace', connector_name: 'Google Drive và Sheets', connector_description: 'Đọc Google Docs và Sheets' },
  ],
};

function membersHandler(url: string) {
  if (url.includes('/api/v1/templates/current')) return jsonResponse(TEMPLATE);
  if (!url.includes('/api/v1/members')) return undefined;
  const query = new URL(url, 'http://test').searchParams;
  const items = MEMBERS.filter((item) => (!query.get('kind') || item.kind === query.get('kind'))
    && (!query.get('role') || item.role_ids.includes(query.get('role')!)));
  return jsonResponse({ items, next_cursor: null });
}

function renderMembers(onSelectMember = vi.fn()) {
  render(<MemoryRouter><WithDirectory>
    <MembersView devUser={MANAGER} selectedMemberId={null} onSelectMember={onSelectMember} />
  </WithDirectory></MemoryRouter>);
  return onSelectMember;
}

describe('MembersView', () => {
  it('Danh bạ: người + agent từ GET /members, lọc kind/role do API làm', async () => {
    const stub = stubFetch(membersHandler);
    const onSelect = renderMembers();
    expect(await screen.findByText('Chuyên viên rà soát 2')).toBeInTheDocument();
    expect(screen.getByText('Điều phối mẫu')).toBeInTheDocument();
    const unavailable = screen.getAllByRole('row').find((row) => row.textContent?.includes('rà soát 2'))!;
    expect(within(unavailable).getByText('Không khả dụng')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Loại member' }));
    fireEvent.click(await screen.findByRole('option', { name: /^Agent/ }));
    await screen.findByText('Điều phối mẫu');
    expect(screen.queryByText('Chuyên viên rà soát 2')).not.toBeInTheDocument();
    expect(stub.callsTo('/api/v1/members').some((call) => call.url.includes('kind=agent'))).toBe(true);

    fireEvent.click(screen.getByRole('button', { name: 'Điều phối mẫu' }));
    expect(onSelect).toHaveBeenCalledWith('sample-orchestrator');
  });

  it('Sơ đồ dùng reports_to thật; agent gốc gắn dưới người giám sát', () => {
    stubFetch(membersHandler);
    const nodes = orgChartNodes(MEMBERS, { user: 'Người', agent: 'Agent', unavailable: 'Không khả dụng' });
    const parent = Object.fromEntries(nodes.map((node) => [node.id, node.parent]));
    expect(parent[REVIEWER]).toBe(MANAGER);
    expect(parent['sample-orchestrator']).toBe(MANAGER);
    expect(nodes.find((node) => node.id === 'user-sample-reviewer-2')?.muted).toBe(true);

    const onSelect = renderMembers();
    fireEvent.click(screen.getByRole('tab', { name: 'Sơ đồ' }));
    const chart = screen.getByRole('region', { name: 'Sơ đồ' });
    fireEvent.click(within(chart).getByRole('button', { name: /Chuyên viên rà soát 1/ }));
    expect(onSelect).toHaveBeenCalledWith(REVIEWER);
  });

  it('Template: role, agent, corpus, effect của version hiện hành; lỗi API hiển thị rõ', async () => {
    stubFetch(membersHandler);
    const onSelect = renderMembers();
    fireEvent.click(screen.getByRole('tab', { name: 'Template' }));
    expect(await screen.findByText('Template mẫu')).toBeInTheDocument();
    expect(screen.getByText('stock-policy')).toBeInTheDocument();
    expect(screen.getByText('assign_task')).toBeInTheDocument();
    expect(screen.getByText('Chuyên viên rà soát')).toBeInTheDocument();
    // Role hiển thị bằng tên thay vì id (effect assign_task gửi cho role reviewer), trong pop-up của effect.
    fireEvent.click(within(screen.getByRole('region', { name: 'Effect' })).getByRole('button', { name: /assign_task/ }));
    const effect = screen.getByRole('dialog', { name: 'assign_task' });
    expect(effect).toHaveTextContent('Role nhận: Chuyên viên rà soát');
    fireEvent.click(within(effect).getByRole('button', { name: /Đóng|Close/ }));
    // Thẻ agent mở pop-up chi tiết; "Mở hồ sơ" chuyển sang Inspector của agent đó.
    fireEvent.click(within(screen.getByRole('region', { name: 'Agent' })).getByRole('button', { name: /Điều phối mẫu/ }));
    fireEvent.click(within(screen.getByRole('dialog', { name: 'Điều phối mẫu' })).getByRole('button', { name: 'Mở hồ sơ' }));
    expect(onSelect).toHaveBeenCalledWith('sample-orchestrator');
    // Tool gộp theo loại connector: mỗi nhóm một thẻ, bấm mở pop-up. Pop-up MCP gộp tool theo connector mà
    // /templates/current trả, kể cả khi không đọc được danh mục connector (ở đây GET /connectors trả 404).
    const tools = screen.getByRole('region', { name: 'Tool' });
    fireEvent.click(within(tools).getByRole('button', { name: /MCP/ }));
    const mcp = screen.getByRole('dialog', { name: 'MCP' });
    fireEvent.click(within(mcp).getByRole('button', { name: /Google Drive và Sheets/ }));
    const google = within(mcp).getByRole('region', { name: 'Google Drive và Sheets' });
    expect(within(google).getByText('ticket_lookup').closest('li')).toHaveTextContent('Tra ticket');
    fireEvent.click(within(mcp).getByRole('button', { name: /Đóng|Close/ }));
    fireEvent.click(within(tools).getByRole('button', { name: /Built-in/ }));
    expect(within(screen.getByRole('dialog', { name: 'Built-in' })).getByText('read_metrics')).toBeInTheDocument();
  });

  it('Template: pop-up MCP là lưới connector; bấm connector đã kết nối xem tool của nó', async () => {
    const google = {
      connector_id: 'google-workspace', name: 'Google Drive và Sheets', description: 'Đọc Google Docs và Sheets',
      enabled: true, origin: 'http://127.0.0.1:8766', reachability: 'reachable', risk_tier: 'RX',
      account: { status: 'connected', email: 'agent@example.com' },
      tools: [{ tool_id: 'ticket_lookup', remote_tool: 'lookup_ticket', bound_agents: [] }],
    };
    const fleet = { ...google, connector_id: 'fleet', name: 'Đội xe', description: 'Mock data đội xe', enabled: false,
      account: null, tools: [] };
    stubFetch((url) => url.includes('/api/v1/connectors')
      ? jsonResponse({ items: [fleet, google], template_version: 3 }) : membersHandler(url));
    renderMembers();
    fireEvent.click(screen.getByRole('tab', { name: 'Template' }));
    const tools = await screen.findByRole('region', { name: 'Tool' });
    fireEvent.click(within(tools).getByRole('button', { name: /MCP/ }));
    const dialog = screen.getByRole('dialog', { name: 'MCP' });
    // Connector chưa kết nối: nút ＋ dẫn sang trang Kết nối.
    expect(await within(dialog).findByRole('link', { name: 'Kết nối Đội xe ở trang Kết nối' })).toHaveAttribute('href', '/settings/connectors');
    fireEvent.click(within(dialog).getByRole('button', { name: /Google Drive và Sheets/ }));
    const detail = within(dialog).getByRole('region', { name: 'Google Drive và Sheets' });
    expect(detail).toHaveTextContent('Đã kết nối với agent@example.com');
    expect(detail).toHaveTextContent('Đọc Google Docs và Sheets');
    expect(within(detail).getByText('ticket_lookup')).toBeInTheDocument();
    fireEvent.click(within(detail).getByRole('button', { name: 'Tất cả connector' }));
    expect(within(dialog).getByRole('link', { name: 'Kết nối Đội xe ở trang Kết nối' })).toBeInTheDocument();
  });

  it('Template chưa cấu hình: báo lỗi template_not_configured', async () => {
    stubFetch((url) => url.includes('/templates/current')
      ? errorResponse(409, 'template_not_configured', 'Org chưa có Template') : membersHandler(url));
    renderMembers();
    fireEvent.click(screen.getByRole('tab', { name: 'Template' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Tổ chức chưa có Template hiện hành');
  });
});

describe('MembersView — cột "Tài khoản Google" (Spec 057 Q10)', () => {
  /** Email tổng hợp `*.example.test`; MANAGER đã liên kết, REVIEWER đã nhập email nhưng chưa đăng nhập. */
  const WITH_GOOGLE = MEMBERS.map((item) => item.member_id === MANAGER
    ? { ...item, google_email: 'manager@org-sample.example.test', google_linked: true }
    : item.member_id === REVIEWER ? { ...item, google_email: 'reviewer@org-sample.example.test', google_linked: false }
      : item);

  function googleHandler(canManage: boolean, onWrite?: (url: string, init?: RequestInit) => Response | undefined) {
    return (url: string, init?: RequestInit) => {
      if (url.includes('/google-identity')) return onWrite?.(url, init);
      if (url.includes('/api/v1/admin/roles')) {
        return canManage ? jsonResponse({ template_version: 3, can_manage: true, roles: [], actions: [] })
          : errorResponse(403, 'forbidden', 'cần admin.view');
      }
      if (url.includes('/api/v1/members')) return jsonResponse({ items: WITH_GOOGLE, next_cursor: null });
      return undefined;
    };
  }
  const rowOf = (name: string) => screen.getAllByRole('row').find((row) => row.textContent?.includes(name))!;

  it('hiện email + trạng thái; người không có role.manage chỉ xem', async () => {
    stubFetch(googleHandler(false));
    renderMembers();
    await screen.findByText('manager@org-sample.example.test');
    expect(screen.getByRole('columnheader', { name: 'Tài khoản Google' })).toBeInTheDocument();
    expect(within(rowOf('Trưởng vận hành kho')).getByText('Đã liên kết')).toBeInTheDocument();
    const reviewer = rowOf('Chuyên viên rà soát 1');
    expect(within(reviewer).getByText('reviewer@org-sample.example.test')).toBeInTheDocument();
    expect(within(reviewer).getByText('Chưa đăng nhập lần nào')).toBeInTheDocument();
    expect(within(rowOf('Chuyên viên rà soát 2')).getByTestId('google-identity')).toHaveTextContent('—');
    expect(screen.queryByRole('button', { name: /Sửa tài khoản Google/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Gỡ liên kết/ })).not.toBeInTheDocument();
  });

  it('role.manage: sửa email (PUT), 409 báo email đã thuộc người khác, lưu được thì đọc lại danh bạ', async () => {
    let conflict = true;
    const stub = stubFetch(googleHandler(true, (_url, init) => {
      if (init?.method !== 'PUT') return undefined;
      if (conflict) { conflict = false; return errorResponse(409, 'google_email_taken', 'email đã dùng'); }
      return jsonResponse({ member_id: REVIEWER, google_email: 'reviewer2@org-sample.example.test', google_linked: false });
    }));
    const onSelect = renderMembers();
    fireEvent.click(await screen.findByRole('button', { name: 'Sửa tài khoản Google của Chuyên viên rà soát 1' }));
    expect(onSelect).not.toHaveBeenCalled();
    const dialog = screen.getByRole('dialog', { name: 'Tài khoản Google của Chuyên viên rà soát 1' });
    const input = within(dialog).getByLabelText('Email Google');
    expect(input).toHaveValue('reviewer@org-sample.example.test');

    fireEvent.change(input, { target: { value: 'khong-phai-email' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lưu' }));
    expect(within(dialog).getByRole('alert')).toHaveTextContent('Email không hợp lệ.');
    expect(stub.callsTo('/google-identity')).toEqual([]);

    fireEvent.change(input, { target: { value: 'reviewer2@org-sample.example.test' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lưu' }));
    expect(await within(dialog).findByText('Email này đã liên kết với một thành viên khác.')).toBeInTheDocument();
    const put = stub.callsTo(`/api/v1/members/${REVIEWER}/google-identity`)[0];
    expect(put.method).toBe('PUT');
    expect(put.body).toEqual({ email: 'reviewer2@org-sample.example.test' });

    const listReads = () => stub.calls.filter((call) => call.method === 'GET' && call.url.includes('/api/v1/members')).length;
    const before = listReads();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lưu' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    await waitFor(() => expect(listReads()).toBeGreaterThan(before));
  });

  it('role.manage: gỡ liên kết qua hộp xác nhận (DELETE); 403 hiện thông báo thiếu quyền', async () => {
    let denied = true;
    const stub = stubFetch(googleHandler(true, (_url, init) => {
      if (init?.method !== 'DELETE') return undefined;
      if (denied) { denied = false; return errorResponse(403, 'forbidden', 'thiếu role.manage'); }
      return new Response(null, { status: 204 });
    }));
    renderMembers();
    fireEvent.click(await screen.findByRole('button', { name: 'Gỡ liên kết tài khoản Google của Trưởng vận hành kho' }));
    const dialog = screen.getByRole('dialog', { name: 'Gỡ liên kết tài khoản Google của Trưởng vận hành kho?' });
    expect(dialog).toHaveTextContent('manager@org-sample.example.test sẽ không đăng nhập cAI được nữa');
    expect(dialog).toHaveTextContent('phiên đăng nhập Google đang mở');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Gỡ liên kết' }));
    expect(await within(dialog).findByText(/Bạn không có quyền sửa tài khoản Google/)).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Gỡ liên kết' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(stub.callsTo(`/api/v1/members/${MANAGER}/google-identity`).map((call) => call.method)).toEqual(['DELETE', 'DELETE']);
  });
});
