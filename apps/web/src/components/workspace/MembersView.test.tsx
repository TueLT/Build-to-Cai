import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { MembersView, orgChartNodes } from './MembersView';
import { MANAGER, MEMBERS, REVIEWER, task, WithDirectory } from '../../test/fixtures';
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
    { tool_id: 'metrics_query', description: 'Đọc số liệu kho', connector: 'fixture_file', remote_tool: null, risk_tier: 'R', builtin: true },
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

function renderMembers(onSelectMember = vi.fn(), selectedMemberId: string | null = null) {
  render(<MemoryRouter><WithDirectory>
    <MembersView devUser={MANAGER} selectedMemberId={selectedMemberId} onSelectMember={onSelectMember} />
  </WithDirectory></MemoryRouter>);
  return onSelectMember;
}

/** Dòng danh bạ (nút) theo tên; sau tên là vị trí nên khớp theo đầu chuỗi. */
const listItem = (name: string) => within(screen.getByRole('complementary', { name: 'Danh bạ' }))
  .getByRole('button', { name: new RegExp(`^${name}`) });
const profileOf = (name: string) => screen.getByRole('article', { name });

describe('MembersView', () => {
  it('Danh bạ: người + agent từ GET /members, lọc kind do API làm, tìm theo tên', async () => {
    const stub = stubFetch(membersHandler);
    const onSelect = renderMembers();
    expect(await screen.findByText('Chuyên viên rà soát 2')).toBeInTheDocument();
    expect(screen.getByText('Điều phối mẫu')).toBeInTheDocument();
    expect(within(listItem('Chuyên viên rà soát 2')).getByText('Không khả dụng')).toBeInTheDocument();
    expect(screen.getByText(/Chọn một người hoặc agent/)).toBeInTheDocument();

    // Tìm không phân biệt dấu.
    const search = screen.getByRole('searchbox', { name: 'Tìm thành viên' });
    fireEvent.change(search, { target: { value: 'ra soat 2' } });
    expect(screen.queryByText('Điều phối mẫu')).not.toBeInTheDocument();
    expect(screen.getByText('Chuyên viên rà soát 2')).toBeInTheDocument();
    fireEvent.change(search, { target: { value: '' } });

    fireEvent.click(within(screen.getByRole('radiogroup', { name: 'Loại member' })).getByRole('radio', { name: /^Agent/ }));
    await waitFor(() => expect(screen.queryByText('Chuyên viên rà soát 2')).not.toBeInTheDocument());
    expect(screen.getByText('Điều phối mẫu')).toBeInTheDocument();
    expect(stub.callsTo('/api/v1/members').some((call) => call.url.includes('kind=agent'))).toBe(true);

    fireEvent.click(listItem('Điều phối mẫu'));
    expect(onSelect).toHaveBeenCalledWith('sample-orchestrator');
    expect(within(profileOf('Điều phối mẫu')).getByRole('heading', { name: 'Điều phối mẫu' })).toBeInTheDocument();
  });

  it('Hồ sơ: việc đang giao cho member, bấm để mở ở trang Công việc', async () => {
    stubFetch(membersHandler);
    const onOpenTask = vi.fn();
    const mine = task({ task_id: 'task-1', objective: 'Rà soát mã hàng A', assignee_ref: REVIEWER });
    render(<MemoryRouter><WithDirectory>
      <MembersView devUser={MANAGER} selectedMemberId={REVIEWER} onSelectMember={vi.fn()}
        tasks={[mine, task({ task_id: 'task-2', objective: 'Việc của người khác', assignee_ref: MANAGER })]} onOpenTask={onOpenTask} />
    </WithDirectory></MemoryRouter>);
    const profile = await screen.findByRole('article', { name: 'Chuyên viên rà soát 1' });
    expect(within(profile).getByRole('heading', { name: 'Việc được giao · 1' })).toBeInTheDocument();
    expect(within(profile).queryByText('Việc của người khác')).not.toBeInTheDocument();
    fireEvent.click(within(profile).getByRole('button', { name: /Rà soát mã hàng A/ }));
    expect(onOpenTask).toHaveBeenCalledWith(mine);
  });

  it('Hồ sơ: bấm cấp trên để chuyển sang hồ sơ người đó ngay trong trang', async () => {
    stubFetch(membersHandler);
    const onSelect = renderMembers(vi.fn(), REVIEWER);
    const profile = await screen.findByRole('article', { name: 'Chuyên viên rà soát 1' });
    fireEvent.click(within(profile).getByRole('button', { name: /Trưởng vận hành kho/ }));
    expect(onSelect).toHaveBeenCalledWith(MANAGER);
    expect(await screen.findByRole('article', { name: 'Trưởng vận hành kho' })).toBeInTheDocument();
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
    // Thẻ agent mở pop-up chi tiết; "Mở hồ sơ" chuyển sang hồ sơ của agent đó ở Danh bạ.
    fireEvent.click(within(screen.getByRole('region', { name: 'Agent' })).getByRole('button', { name: /Điều phối mẫu/ }));
    fireEvent.click(within(screen.getByRole('dialog', { name: 'Điều phối mẫu' })).getByRole('button', { name: 'Mở hồ sơ' }));
    expect(onSelect).toHaveBeenCalledWith('sample-orchestrator');
    expect(screen.getByRole('tab', { name: 'Danh bạ' })).toHaveAttribute('aria-selected', 'true');
    fireEvent.click(screen.getByRole('tab', { name: 'Template' }));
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
    expect(within(screen.getByRole('dialog', { name: 'Built-in' })).getByText('metrics_query')).toBeInTheDocument();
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
  it('hồ sơ hiện email + trạng thái; người không có role.manage chỉ xem', async () => {
    stubFetch(googleHandler(false));
    renderMembers(vi.fn(), MANAGER);
    await screen.findByText('manager@org-sample.example.test');
    const manager = within(profileOf('Trưởng vận hành kho')).getByTestId('google-identity');
    expect(manager).toHaveTextContent('Tài khoản Google');
    expect(within(manager).getByText('Đã liên kết')).toBeInTheDocument();
    fireEvent.click(listItem('Chuyên viên rà soát 1'));
    const reviewer = within(profileOf('Chuyên viên rà soát 1')).getByTestId('google-identity');
    expect(within(reviewer).getByText('reviewer@org-sample.example.test')).toBeInTheDocument();
    expect(within(reviewer).getByText('Chưa đăng nhập lần nào')).toBeInTheDocument();
    fireEvent.click(listItem('Chuyên viên rà soát 2'));
    expect(within(profileOf('Chuyên viên rà soát 2')).getByTestId('google-identity')).toHaveTextContent('Chưa gắn tài khoản Google');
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
    const onSelect = renderMembers(vi.fn(), REVIEWER);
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
    renderMembers(vi.fn(), MANAGER);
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

describe('MembersView — quản trị thành viên (Spec 061)', () => {
  const ROLES = [
    { role_id: 'reviewer', title: 'Chuyên viên rà soát', responsibilities: '', reports_to: null, permissions: [] },
    { role_id: 'ops-manager', title: 'Trưởng vận hành', responsibilities: '', reports_to: null, permissions: [] },
  ];
  const AGENT = 'sample-orchestrator';

  function adminHandler(canManage: boolean, onWrite?: (url: string, init?: RequestInit) => Response | undefined) {
    return (url: string, init?: RequestInit) => {
      if (url.includes('/api/v1/admin/members')) return onWrite?.(url, init);
      if (url.includes('/api/v1/admin/roles')) {
        return canManage ? jsonResponse({ org_id: 'org-sample', template_version: 3, can_manage: true, roles: ROLES })
          : errorResponse(403, 'forbidden', 'cần admin.view');
      }
      if (url.includes('/api/v1/members')) return jsonResponse({ items: MEMBERS, next_cursor: null });
      return undefined;
    };
  }
  const receipt = (id: string) => jsonResponse({ member_id: id, template_version: 4, digest: 'd4' });
  const memberReads = (stub: ReturnType<typeof stubFetch>) =>
    stub.calls.filter((call) => call.method === 'GET' && call.url.includes('/api/v1/members')).length;

  it('người không có role.manage không thấy nút thêm, sửa, gỡ', async () => {
    stubFetch(adminHandler(false));
    renderMembers(vi.fn(), REVIEWER);
    await screen.findByRole('article', { name: 'Chuyên viên rà soát 1' });
    expect(screen.queryByRole('button', { name: 'Thêm thành viên' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Sửa Chuyên viên rà soát 1' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Gỡ Chuyên viên rà soát 1 khỏi org' })).not.toBeInTheDocument();
  });

  it('thêm thành viên: chọn nhiều role, gửi POST kèm version đang xem, rồi đọc lại danh bạ', async () => {
    const stub = stubFetch(adminHandler(true, (_url, init) => (init?.method === 'POST' ? receipt('user-sample-moi') : undefined)));
    renderMembers();
    fireEvent.click(await screen.findByRole('button', { name: 'Thêm thành viên' }));
    const dialog = screen.getByRole('dialog', { name: 'Thêm thành viên' });
    const save = within(dialog).getByRole('button', { name: 'Lưu' });
    expect(save).toBeDisabled();
    fireEvent.change(within(dialog).getByLabelText('Mã thành viên'), { target: { value: 'Sai Ma' } });
    expect(save).toBeDisabled();
    fireEvent.change(within(dialog).getByLabelText('Mã thành viên'), { target: { value: 'user-sample-moi' } });
    fireEvent.change(within(dialog).getByLabelText('Tên hiển thị'), { target: { value: 'Chuyên viên mới' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Role' }));
    fireEvent.click(screen.getByRole('option', { name: /Chuyên viên rà soát/ }));
    fireEvent.click(screen.getByRole('option', { name: /Trưởng vận hành/ }));
    const chips = within(dialog).getByRole('list', { name: 'Role đã chọn' });
    expect(within(chips).getByText('Chuyên viên rà soát')).toBeInTheDocument();
    expect(within(chips).getByText('Trưởng vận hành')).toBeInTheDocument();
    expect(save).toBeEnabled();
    const before = memberReads(stub);
    fireEvent.click(save);
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    const post = stub.callsTo('/api/v1/admin/members')[0];
    expect(post.method).toBe('POST');
    expect(post.body).toEqual({
      member_id: 'user-sample-moi', display_name: 'Chuyên viên mới', role_ids: ['reviewer', 'ops-manager'], reports_to: null,
      availability: 'available', position: null, responsibilities: null, expected_template_version: 3,
    });
    await waitFor(() => expect(memberReads(stub)).toBeGreaterThan(before));
  });

  it('sửa người: PUT các trường của người; lỗi 409 của server hiện trong hộp thoại', async () => {
    let conflict = true;
    const stub = stubFetch(adminHandler(true, (_url, init) => {
      if (init?.method !== 'PUT') return undefined;
      if (conflict) { conflict = false; return errorResponse(409, 'conflict', 'Template đã có version mới. Tải lại trước khi lưu để tránh ghi đè.'); }
      return receipt(REVIEWER);
    }));
    renderMembers(vi.fn(), REVIEWER);
    fireEvent.click(await screen.findByRole('button', { name: 'Sửa Chuyên viên rà soát 1' }));
    const dialog = screen.getByRole('dialog', { name: 'Sửa Chuyên viên rà soát 1' });
    expect(within(dialog).queryByLabelText('Mã thành viên')).not.toBeInTheDocument();
    fireEvent.change(within(dialog).getByLabelText('Tên hiển thị'), { target: { value: 'Chuyên viên rà soát (đã sửa)' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lưu' }));
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('Template đã có version mới');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lưu' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    const put = stub.callsTo(`/api/v1/admin/members/${REVIEWER}`)[1];
    expect(put.method).toBe('PUT');
    expect(put.body).toMatchObject({ display_name: 'Chuyên viên rà soát (đã sửa)', role_ids: ['reviewer'], reports_to: MANAGER,
      availability: 'available', expected_template_version: 3 });
  });

  it('sửa agent: chỉ có agent cấp trên và người giám sát; PUT không gửi trường của người', async () => {
    const stub = stubFetch(adminHandler(true, (_url, init) => (init?.method === 'PUT' ? receipt(AGENT) : undefined)));
    renderMembers(vi.fn(), AGENT);
    fireEvent.click(await screen.findByRole('button', { name: 'Sửa Điều phối mẫu' }));
    const dialog = screen.getByRole('dialog', { name: 'Sửa Điều phối mẫu' });
    expect(within(dialog).queryByLabelText('Tên hiển thị')).not.toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: 'Agent cấp trên' })).toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: 'Người giám sát' })).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lưu' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(stub.callsTo(`/api/v1/admin/members/${AGENT}`)[0].body)
      .toEqual({ reports_to: null, supervisor_id: MANAGER, expected_template_version: 3 });
  });

  it('chỉ người mới có nút Gỡ; gỡ qua hộp xác nhận, server chặn thì hiện lý do', async () => {
    let blocked = true;
    const stub = stubFetch(adminHandler(true, (_url, init) => {
      if (init?.method !== 'DELETE') return undefined;
      if (blocked) { blocked = false; return errorResponse(409, 'conflict', 'Người này đang giám sát agent: x. Đổi người giám sát trước.'); }
      return receipt('user-sample-reviewer-2');
    }));
    renderMembers(vi.fn(), AGENT);
    const agent = await screen.findByRole('article', { name: 'Điều phối mẫu' });
    expect(within(agent).queryByRole('button', { name: /^Gỡ / })).not.toBeInTheDocument();
    fireEvent.click(listItem('Chuyên viên rà soát 2'));
    fireEvent.click(screen.getByRole('button', { name: 'Gỡ Chuyên viên rà soát 2 khỏi org' }));
    const dialog = screen.getByRole('dialog', { name: 'Gỡ Chuyên viên rà soát 2 khỏi org?' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Gỡ khỏi org' }));
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('đang giám sát agent');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Gỡ khỏi org' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    const calls = stub.callsTo('/api/v1/admin/members/user-sample-reviewer-2');
    expect(calls.map((call) => call.method)).toEqual(['DELETE', 'DELETE']);
    expect(calls[0].url).toContain('expected_template_version=3');
  });

  it('Sơ đồ: chọn một người thì đổi được "Báo cáo cho", lưu bằng PUT chỉ có reports_to', async () => {
    const stub = stubFetch(adminHandler(true, (_url, init) => (init?.method === 'PUT' ? receipt(REVIEWER) : undefined)));
    render(<MemoryRouter><WithDirectory>
      <MembersView devUser={MANAGER} selectedMemberId={REVIEWER} onSelectMember={vi.fn()} />
    </WithDirectory></MemoryRouter>);
    fireEvent.click(await screen.findByRole('tab', { name: 'Sơ đồ' }));
    const panel = await screen.findByRole('region', { name: 'Chỉnh sửa Chuyên viên rà soát 1' });
    const save = within(panel).getByRole('button', { name: 'Lưu' });
    expect(save).toBeDisabled();
    fireEvent.click(within(panel).getByRole('button', { name: 'Báo cáo cho' }));
    fireEvent.click(screen.getByRole('option', { name: /Không có/ }));
    expect(save).toBeEnabled();
    fireEvent.click(save);
    expect(await within(panel).findByRole('status')).toHaveTextContent('Đã lưu: Template version 4.');
    expect(stub.callsTo(`/api/v1/admin/members/${REVIEWER}`)[0].body).toEqual({ reports_to: null, expected_template_version: 3 });
  });

  it('Sơ đồ: người không có role.manage không thấy khung chỉnh sửa', async () => {
    stubFetch(adminHandler(false));
    render(<MemoryRouter><WithDirectory>
      <MembersView devUser={MANAGER} selectedMemberId={REVIEWER} onSelectMember={vi.fn()} />
    </WithDirectory></MemoryRouter>);
    fireEvent.click(await screen.findByRole('tab', { name: 'Sơ đồ' }));
    await screen.findByLabelText('Sơ đồ');
    expect(screen.queryByRole('region', { name: /^Chỉnh sửa / })).not.toBeInTheDocument();
  });
});

/** Trang Agent đã gộp vào Thành viên: hồ sơ agent có tab Cấu hình (trình sửa), Memory; tạo agent từ danh bạ. */
describe('MembersView — hồ sơ agent', () => {
  const ORCH = 'sample-orchestrator';
  const CONFIG = {
    agent_id: ORCH, name: 'Điều phối mẫu', description: 'Điều phối', role: 'Điều phối', applied_revision: 0, pending_revision: null,
    version: 0, template_version: 3, instructions: 'Điều phối việc.', model_ref: 'model-a', model_catalog: ['model-a'],
    model_labels: {}, delegate_agent_ids: [], tool_ids: [], tool_catalog: [], skill_ids: [], skill_catalog: [],
  };
  const MEMORY = { agent_id: ORCH, items: [], limits: { index_path: '/memories/MEMORY.md', max_lines: 200, max_chars: 25600 } };
  const OPTIONS = {
    template_version: 3, supervisor_roles: ['ops-manager'], model_catalog: ['model-a'], model_labels: {}, default_model_ref: 'model-a',
    tool_options: [], corpus_options: [], skill_options: [], effect_options: [], delegate_options: [], parent_options: [],
  };

  /** Danh bạ + cấu hình agent; `config` = null thì GET cấu hình trả `demo_configuration_only` (như `production`). */
  function agentHandler({ config = CONFIG as object | null, members = MEMBERS, extra }: {
    config?: object | null; members?: typeof MEMBERS; extra?: (url: string, init?: RequestInit) => Response | undefined;
  } = {}) {
    return (url: string, init?: RequestInit) => {
      const handled = extra?.(url, init);
      if (handled) return handled;
      if (url.includes(`/api/v1/agents/${ORCH}/configuration`)) {
        return config ? jsonResponse(config) : errorResponse(403, 'demo_configuration_only', 'Config editor chỉ bật ở local/test/demo');
      }
      if (url.includes('/memory')) return jsonResponse(MEMORY);
      if (url.includes(`/api/v1/members/${ORCH}`)) {
        return jsonResponse({ ...members.find((item) => item.member_id === ORCH), agent: { instructions: 'Điều phối việc.',
          model_ref: 'model-a', tools: ['metrics_query'], corpora: ['stock-policy'], effects: ['assign_task'], delegate_ids: [] } });
      }
      if (url.includes('/api/v1/members')) {
        const kind = new URL(url, 'http://test').searchParams.get('kind');
        return jsonResponse({ items: members.filter((item) => !kind || item.kind === kind), next_cursor: null });
      }
      return undefined;
    };
  }

  function renderAgent(selectedMemberId: string | null = ORCH) {
    render(<MemoryRouter><WithDirectory>
      <MembersView devUser={MANAGER} selectedMemberId={selectedMemberId} onSelectMember={vi.fn()} />
    </WithDirectory></MemoryRouter>);
  }

  it('tab Cấu hình: sửa giữ nguyên khi đổi tab con; đổi member khi còn thay đổi chưa lưu thì hỏi trước', async () => {
    stubFetch(agentHandler());
    renderAgent();
    fireEvent.click(await screen.findByRole('tab', { name: 'Cấu hình' }));
    fireEvent.change(await screen.findByLabelText('Instructions'), { target: { value: 'Hướng dẫn mới' } });
    // Đổi tab con không mất gì, không hỏi.
    fireEvent.click(screen.getByRole('tab', { name: 'Tổng quan' }));
    fireEvent.click(screen.getByRole('tab', { name: 'Cấu hình' }));
    expect(screen.getByLabelText('Instructions')).toHaveValue('Hướng dẫn mới');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

    // Chọn người khác: hỏi; Hủy thì ở lại với thay đổi.
    fireEvent.click(listItem('Chuyên viên rà soát 1'));
    const dialog = screen.getByRole('dialog', { name: 'Bỏ thay đổi chưa lưu?' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Hủy' }));
    expect(profileOf('Điều phối mẫu')).toBeInTheDocument();
    expect(screen.getByLabelText('Instructions')).toHaveValue('Hướng dẫn mới');

    // Bỏ thay đổi thì chuyển.
    fireEvent.click(listItem('Chuyên viên rà soát 1'));
    fireEvent.click(within(screen.getByRole('dialog', { name: 'Bỏ thay đổi chưa lưu?' })).getByRole('button', { name: 'Bỏ thay đổi' }));
    expect(await screen.findByRole('article', { name: 'Chuyên viên rà soát 1' })).toBeInTheDocument();
    // Hồ sơ người không có tab con.
    expect(screen.queryByRole('tab', { name: 'Cấu hình' })).not.toBeInTheDocument();
  });

  it('có tab Cấu hình thì Tổng quan chỉ còn corpus và effect; tab Memory hiện kho memory', async () => {
    stubFetch(agentHandler());
    renderAgent();
    expect(await screen.findByRole('tab', { name: 'Cấu hình' })).toBeInTheDocument();
    const profile = profileOf('Điều phối mẫu');
    expect(await within(profile).findByRole('heading', { name: 'Tri thức và effect' })).toBeInTheDocument();
    expect(await within(profile).findByText('stock-policy')).toBeInTheDocument();
    expect(within(profile).queryByText('metrics_query')).not.toBeInTheDocument();
    expect(within(profile).queryByRole('button', { name: 'Xem instructions' })).not.toBeInTheDocument();
    // Không còn nút "Cấu hình" sang trang khác.
    expect(within(profile).queryByRole('button', { name: 'Cấu hình' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('tab', { name: 'Memory' }));
    expect(await screen.findByText('Kho memory còn trống.')).toBeInTheDocument();
  });

  it('production (GET cấu hình bị demo_configuration_only): không có tab Cấu hình, Tổng quan hiện đủ cấu hình chỉ đọc', async () => {
    stubFetch(agentHandler({ config: null }));
    renderAgent();
    const profile = await screen.findByRole('article', { name: 'Điều phối mẫu' });
    expect(await within(profile).findByRole('heading', { name: 'Cấu hình agent' })).toBeInTheDocument();
    expect(await within(profile).findByText('metrics_query')).toBeInTheDocument();
    expect(screen.queryByRole('tab', { name: 'Cấu hình' })).not.toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Tổng quan' })).toBeInTheDocument();
  });

  it('agent bị tắt (MemberView.disabled) có badge ở danh sách và đầu hồ sơ', async () => {
    const members = MEMBERS.map((item) => (item.member_id === ORCH ? { ...item, disabled: true } : item));
    stubFetch(agentHandler({ members }));
    renderAgent();
    expect(await within(await screen.findByRole('article', { name: 'Điều phối mẫu' })).findByText('Đã tắt')).toBeInTheDocument();
    await waitFor(() => expect(within(listItem('Điều phối mẫu')).getByText('Đã tắt')).toBeInTheDocument());
  });

  it('Spec 014: có agent.create thì tạo agent ngay trong danh bạ; tạo xong mở hồ sơ agent mới ở tab Cấu hình', async () => {
    let created = false;
    const NEW = { member_id: 'kho-moi', kind: 'agent' as const, display_name: 'Kho mới', position: 'Tra cứu', responsibilities: '',
      role_ids: [], reports_to: null, supervisor_ref: MANAGER, availability: 'available' as const, agent: null };
    const stub = stubFetch(agentHandler({
      members: MEMBERS,
      extra: (url, init) => {
        if (url.includes('/creation-options')) return jsonResponse(OPTIONS);
        if (url.endsWith('/api/v1/agents') && init?.method === 'POST') {
          created = true;
          return jsonResponse({ agent_id: 'kho-moi', template_version: 4, disabled: false, revision: 0 }, 201);
        }
        if (url.includes('/api/v1/agents/kho-moi/configuration')) return jsonResponse({ ...CONFIG, agent_id: 'kho-moi', name: 'Kho mới' });
        if (url.includes('/api/v1/members') && !url.includes('/members/') && created) {
          return jsonResponse({ items: [...MEMBERS, NEW], next_cursor: null });
        }
        return undefined;
      },
    }));
    renderAgent(null);
    // Không có role.manage: chỉ một nút "Tạo agent", không có menu.
    fireEvent.click(await screen.findByRole('button', { name: 'Tạo agent' }));
    const form = screen.getByRole('form', { name: 'Tạo agent mới' });
    fireEvent.change(screen.getByLabelText(/ID agent/), { target: { value: 'kho-moi' } });
    fireEvent.change(screen.getByLabelText('Tên agent'), { target: { value: 'Kho mới' } });
    fireEvent.change(screen.getByLabelText('Chuyên môn'), { target: { value: 'Tra cứu' } });
    fireEvent.change(screen.getByLabelText('Instructions'), { target: { value: 'Chỉ dẫn' } });
    fireEvent.submit(form);
    expect(await screen.findByRole('status')).toHaveTextContent('Đã tạo agent kho-moi (Template v4).');
    expect(stub.calls.filter((call) => call.method === 'POST')[0].body).toMatchObject({ member_id: 'kho-moi', expected_template_version: 3 });
    const profile = await screen.findByRole('article', { name: 'Kho mới' });
    expect(await within(profile).findByRole('tab', { name: 'Cấu hình' })).toHaveAttribute('aria-selected', 'true');
    expect(await within(profile).findByRole('form', { name: 'Sửa cấu hình agent' })).toBeInTheDocument();
  });

  it('có cả role.manage và agent.create: nút "Thêm" mở menu Thêm người / Tạo agent', async () => {
    stubFetch(agentHandler({ extra: (url) => url.includes('/creation-options') ? jsonResponse(OPTIONS)
      : url.includes('/api/v1/admin/roles') ? jsonResponse({ template_version: 3, can_manage: true, roles: [], actions: [] }) : undefined }));
    renderAgent(null);
    fireEvent.click(await screen.findByRole('button', { name: 'Thêm' }));
    fireEvent.click(screen.getByRole('option', { name: 'Tạo agent' }));
    expect(screen.getByRole('form', { name: 'Tạo agent mới' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Thêm' }));
    fireEvent.click(screen.getByRole('option', { name: 'Thêm người' }));
    expect(screen.getByRole('dialog', { name: 'Thêm thành viên' })).toBeInTheDocument();
  });
});
