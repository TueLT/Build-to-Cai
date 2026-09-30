import { fireEvent, render, screen, within } from '@testing-library/react';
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
    expect(await screen.findByText('Chuyên viên rà soát 2 (mẫu)')).toBeInTheDocument();
    expect(screen.getByText('Điều phối mẫu')).toBeInTheDocument();
    const unavailable = screen.getAllByRole('row').find((row) => row.textContent?.includes('rà soát 2'))!;
    expect(within(unavailable).getByText('Không khả dụng')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Loại member' }));
    fireEvent.click(await screen.findByRole('option', { name: /^Agent/ }));
    await screen.findByText('Điều phối mẫu');
    expect(screen.queryByText('Chuyên viên rà soát 2 (mẫu)')).not.toBeInTheDocument();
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
