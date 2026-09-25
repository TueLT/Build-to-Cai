import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { MembersView, orgChartNodes } from './MembersView';
import { MANAGER, MEMBERS, REVIEWER, WithDirectory } from '../../test/fixtures';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';

const TEMPLATE = {
  template_id: '_sample', org_id: 'org-sample', name: 'Template mẫu', description: 'Mô tả mẫu', digest: 'd', version: 3,
  investigate_gate: false,
  roles: [{ role_id: 'reviewer', title: 'Chuyên viên rà soát', responsibilities: 'Rà soát', reports_to: 'ops-manager' }],
  agents: [{ member_id: 'sample-orchestrator', display_name: 'Điều phối mẫu', position: 'Điều phối', supervisor_role: 'ops-manager',
    delegation_role: 'coordinator', delegate_ids: ['stock-analyst'], details: null }],
  corpora: [{ corpus_id: 'stock-policy', description: 'Quy định mẫu', strategy: 'full_context', requires_approval: false }],
  effects: [{ effect_type: 'assign_task', description: 'Giao rà soát', recipient_role: 'reviewer', requires_approval: true }],
  tools: [
    { tool_id: 'read_metrics', description: 'Đọc số liệu kho', connector: 'fixture_file', remote_tool: null, risk_tier: 'R', builtin: true },
    { tool_id: 'ticket_lookup', description: 'Tra ticket', connector: 'mcp', remote_tool: 'lookup_ticket', risk_tier: 'RX', builtin: false },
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
  render(<WithDirectory><MembersView devUser={MANAGER} selectedMemberId={null} onSelectMember={onSelectMember} /></WithDirectory>);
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
    renderMembers();
    fireEvent.click(screen.getByRole('tab', { name: 'Template' }));
    expect(await screen.findByText('Template mẫu')).toBeInTheDocument();
    expect(screen.getByText('stock-policy')).toBeInTheDocument();
    expect(screen.getByText('assign_task')).toBeInTheDocument();
    expect(screen.getByText('Chuyên viên rà soát')).toBeInTheDocument();
    // Tool bind trong Template kèm risk tier (Spec 012 §7); tool connector ghi rõ connector và tool phía server.
    const tools = screen.getByRole('region', { name: 'Tool' });
    const mcp = within(tools).getByText('ticket_lookup').closest('li')!;
    expect(mcp).toHaveTextContent('Mức rủi ro: RX');
    expect(mcp).toHaveTextContent('mcp');
    expect(mcp).toHaveTextContent('lookup_ticket');
    expect(within(tools).getByText('read_metrics').closest('li')).toHaveTextContent('Built-in');
  });

  it('Template chưa cấu hình: báo lỗi template_not_configured', async () => {
    stubFetch((url) => url.includes('/templates/current')
      ? errorResponse(409, 'template_not_configured', 'Org chưa có Template') : membersHandler(url));
    renderMembers();
    fireEvent.click(screen.getByRole('tab', { name: 'Template' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Tổ chức chưa có Template hiện hành');
  });
});
