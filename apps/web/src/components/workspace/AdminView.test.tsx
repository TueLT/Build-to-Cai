import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { AdminView, useAdminAccess } from './AdminView';
import { Sidebar } from './Sidebar';
import { DEV_PERSONAS } from '../../api/identities';
import { WithDirectory } from '../../test/fixtures';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';

/** Dữ liệu tổng hợp theo contract `/api/v1/admin/*` (Spec 013); không phải dữ liệu thật. */
const ADMIN = 'user-sample-admin';
const T0 = '2026-09-26T08:00:00Z';

const OVERVIEW = {
  org_id: 'org-sample', window_start: T0, generated_at: T0, runs_running: 2, runs_waiting: 3, runs_failed: 1,
  approvals_pending: 4, approvals_expired: 0, dead_letters: 1, tool_call_errors: 5, tracing_enabled: false,
  trace_links_enabled: true,
};

function run(id: string, overrides: Record<string, unknown> = {}) {
  return {
    run_id: id, status: 'succeeded', wait_reason: null, agent_id: 'sample-orchestrator', initiator_id: 'user-sample-manager',
    parent_run_id: null, request_id: 'req-1', conversation_id: 'conv-1', failure_code: null, created_at: T0, updated_at: T0,
    sequence: 10, trace_id: id, trace_url: null, ...overrides,
  };
}

const CONNECTORS = {  template_version: 2,
  servers: [
    { origin: 'http://127.0.0.1:8765', server_ref: 'env:MCP_SERVICEDESK_URL', allowlisted: true, reachability: 'reachable',
      error_code: null, latency_ms: 12, checked_at: T0, cached: false, tool_ids: ['ticket_lookup'] },
    { origin: 'https://mcp.example.test', server_ref: 'env:MCP_OTHER_URL', allowlisted: true, reachability: 'unreachable',
      error_code: 'timeout', latency_ms: 5000, checked_at: T0, cached: true, tool_ids: ['other_lookup'] },
  ],
  tools: [
    { tool_id: 'ticket_lookup', connector: 'mcp', remote_tool: 'lookup_ticket', risk_tier: 'R', server_ref: 'env:MCP_SERVICEDESK_URL',
      server_origin: 'http://127.0.0.1:8765', input_schema_digest: 'sha256:abcdef0123456789abcdef', drift: 'in_sync',
      drift_reason: null, bound_agents: ['kb-researcher'], allow_write: false,
      limits: { max_output_chars: 20000, max_response_bytes: 1000000, timeout_seconds: 20, custom: ['max_output_chars'] } },
    { tool_id: 'other_lookup', connector: 'mcp', remote_tool: 'search', risk_tier: 'RX', server_ref: 'env:MCP_OTHER_URL',
      server_origin: 'https://mcp.example.test', input_schema_digest: 'sha256:1234', drift: 'drift',
      drift_reason: 'schema_changed', bound_agents: [] },
  ],
  recent_calls: [
    { sequence: 7, created_at: T0, requester_id: 'user-b-desk-head', agent_id: 'kb-researcher', run_id: 'run-9',
      tool_id: 'ticket_lookup', decision: 'allow', result: 'timeout', duration_ms: 20000, target_origin: null, call_id: 'c1' },
  ],
};

/** Dữ liệu role config tổng hợp theo contract `/api/v1/admin/roles` (Spec 056). */
const PERSON_ADMIN = { id: 'user-sample-admin', display_name: 'Quản trị org mẫu' };
const PERSON_MANAGER = { id: 'user-sample-manager', display_name: 'Trưởng vận hành kho' };
const PERSON_REVIEWER_1 = { id: 'user-sample-reviewer-1', display_name: 'Chuyên viên rà soát 1' };
const AGENT_ORCH = { id: 'sample-orchestrator', display_name: 'Điều phối kho' };
const AGENT_ANALYST = { id: 'stock-analyst', display_name: 'Phân tích tồn kho' };

const ROLES = {
  org_id: 'org-sample', template_version: 2, can_manage: true,
  available_people: [PERSON_ADMIN, PERSON_MANAGER, PERSON_REVIEWER_1,
    { id: 'user-sample-no-role', display_name: 'Tài khoản kiểm thử không có role' }],
  available_agents: [AGENT_ORCH, AGENT_ANALYST],
  roles: [
    { role_id: 'org-admin', title: 'Quản trị org', responsibilities: 'Toàn quyền để kiểm thử', reports_to: null,
      people: [PERSON_ADMIN], agents: [],
      permissions: [{ action: 'admin.view', resource: 'org:org-sample' }, { action: 'role.manage', resource: 'org:org-sample' }] },
    { role_id: 'ops-manager', title: 'Trưởng vận hành kho', responsibilities: '', reports_to: 'area-director',
      people: [PERSON_MANAGER], agents: [AGENT_ORCH],
      permissions: [{ action: 'agent.execute', resource: 'agent:sample-orchestrator' }] },
    { role_id: 'reviewer', title: 'Chuyên viên rà soát', responsibilities: '', reports_to: 'ops-manager',
      people: [PERSON_REVIEWER_1], agents: [],
      permissions: [{ action: 'source.read', resource: 'tool:read_metrics' }] },
  ],
};

const RECEIPT = { role_id: 'role-moi', template_version: 3, digest: 'sha256:cccccccccccccccccccccccccccccccc' };

function query(url: string) {
  return new URL(url, 'http://test').searchParams;
}

function adminHandler(url: string, init?: RequestInit) {
  if (url.includes('/api/v1/admin/overview')) return jsonResponse(OVERVIEW);
  if (url.includes('/api/v1/admin/runs')) {
    const params = query(url);
    if (params.get('cursor') === 'c-runs') return jsonResponse({ items: [run('run-older', { sequence: 5 })], next_cursor: null });
    const items = [run('run-traced', { trace_url: 'https://trace.example.test/r/run-traced' }), run('run-plain', {
      status: 'failed', failure_code: 'loop_budget_exceeded' })].filter((item) => !params.get('status') || item.status === params.get('status'));
    return jsonResponse({ items, next_cursor: params.get('status') ? null : 'c-runs' });
  }
  if (url.includes('/api/v1/admin/requests')) {
    return jsonResponse({ items: [{ request_id: 'req-dead', conversation_id: 'conv-1', requester_id: 'user-sample-manager',
      target_agent_id: 'sample-orchestrator', status: 'failed', run_id: null, enqueue_sequence: 1, attempts: 3,
      lease_expires_at: null, next_attempt_at: null, failure_code: 'attempts_exhausted', claimed_at: null, created_at: T0,
      updated_at: T0, sequence: 3 }], next_cursor: null });
  }
  if (url.includes('/api/v1/admin/approvals')) {
    return jsonResponse({ items: [
      { proposal_id: 'run-1:proposal', revision: 1, kind: 'effect', action: 'assign_task', status: 'approved', state: 'approved',
        run_id: 'run-1', approver_ref: 'user-sample-manager', recipient_ref: 'user-sample-reviewer-1', created_at: T0, expires_at: T0,
        sequence: 2, decision: { decision_id: 'd1', actor_id: 'user-sample-manager', choice: 'approve', decided_at: T0 } },
      { proposal_id: 'run-2:step:1', revision: 1, kind: 'step', action: 'step.approval', status: 'pending', state: 'expired',
        run_id: 'run-2', approver_ref: 'user-sample-manager', recipient_ref: 'stock-analyst', created_at: T0, expires_at: T0,
        sequence: 1, decision: null },
    ], next_cursor: null });
  }
  if (url.includes('/api/v1/admin/connectors')) return jsonResponse(CONNECTORS);
  if (url.includes('/api/v1/admin/audit')) {
    return jsonResponse({ items: [{ event_id: 'a1', sequence: 9, created_at: T0, event: 'authorization:admin.view',
      actor_id: 'user-sample-manager', agent_id: null, run_id: null, resource_type: 'admin', resource_id: 'org-sample',
      decision: 'deny', reason_code: 'viewer_denied', policy_version: null, call_id: null, connector: null, target_origin: null,
      duration_ms: null }], next_cursor: null });
  }
  if (url.includes('/api/v1/admin/template-versions/diff')) {
    return jsonResponse({ from_version: 1, to_version: 2, from_digest: 'sha256:a', to_digest: 'sha256:b', files: [
      { file: 'agents/sample-orchestrator.yaml', change: 'changed', fields: [{ path: 'instructions', change: 'changed' }] },
      { file: 'fixtures/new.json', change: 'added', fields: [] },
    ] });
  }
  if (url.includes('/api/v1/admin/template-versions')) {
    return jsonResponse({ items: [
      { version: 2, template_id: '_sample', digest: 'sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb', created_by: 'agent-editor', created_at: T0, current: true },
      { version: 1, template_id: '_sample', digest: 'sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', created_by: 'seed', created_at: T0, current: false },
    ], next_cursor: null });
  }
  if (url.includes('/api/v1/admin/roles')) {
    const method = init?.method ?? 'GET';
    if (method === 'POST' || method === 'PUT' || method === 'DELETE') return jsonResponse(RECEIPT);
    return jsonResponse(ROLES);
  }
  return undefined;
}

function renderAdmin() {
  render(<WithDirectory><AdminView devUser={ADMIN} /></WithDirectory>);
}

function openTab(name: string) {
  fireEvent.click(screen.getByRole('tab', { name }));
}

describe('AdminView', () => {
  it('Tổng quan: đang chạy/chờ theo trạng thái hiện tại, sự kiện trong 24 giờ, tracing tắt, link trace có cấu hình', async () => {
    const stub = stubFetch(adminHandler);
    renderAdmin();
    const current = await screen.findByRole('region', { name: 'Hiện tại' });
    expect(within(current).getByRole('region', { name: 'Run đang chạy' })).toHaveTextContent('2');
    expect(within(current).getByRole('region', { name: 'Run đang chờ' })).toHaveTextContent('3');
    expect(within(current).getByRole('region', { name: 'Phê duyệt đang chờ' })).toBeInTheDocument();
    expect(within(current).queryByRole('region', { name: 'Run lỗi' })).not.toBeInTheDocument();
    const events = screen.getByRole('region', { name: '24 giờ gần nhất' });
    expect(within(events).getByRole('region', { name: 'Run lỗi' })).toHaveTextContent('1');
    expect(within(events).getByRole('region', { name: 'Phê duyệt hết hạn' })).toBeInTheDocument();
    expect(within(events).getByRole('region', { name: 'Lỗi tool call' })).toHaveTextContent('5');
    expect(within(events).getByRole('region', { name: 'Request dead letter' })).toHaveTextContent('1');
    expect(within(events).queryByRole('region', { name: 'Run đang chạy' })).not.toBeInTheDocument();
    expect(screen.getByText('Tắt (không gửi dữ liệu ra ngoài)')).toBeInTheDocument();
    expect(screen.getByText('Có (CAI_TRACE_URL_TEMPLATE)')).toBeInTheDocument();
    expect(stub.callsTo('/api/v1/admin/overview')[0].headers['X-Dev-User']).toBe(ADMIN);
  });

  it('403 hiện lỗi quyền, không có dữ liệu', async () => {
    stubFetch((url) => url.includes('/admin/') ? errorResponse(403, 'forbidden', 'viewer_denied') : undefined);
    renderAdmin();
    expect(await screen.findByRole('alert')).toHaveTextContent('Không đủ quyền');
  });

  it('Runs & hàng đợi: link "Mở trace" chỉ khi có trace_url, lọc trạng thái, tải thêm, dead letter', async () => {
    const stub = stubFetch(adminHandler);
    renderAdmin();
    openTab('Runs & hàng đợi');
    const runs = await screen.findByRole('table', { name: 'Run' });
    const traced = within(runs).getByText('run-traced').closest('tr')!;
    expect(within(traced).getByRole('link', { name: 'Mở trace' })).toHaveAttribute('href', 'https://trace.example.test/r/run-traced');
    const plain = within(runs).getByText('run-plain').closest('tr')!;
    expect(within(plain).queryByRole('link')).not.toBeInTheDocument();
    expect(within(plain).getByText('loop_budget_exceeded')).toBeInTheDocument();

    fireEvent.click((await screen.findAllByRole('button', { name: 'Tải thêm' }))[0]);
    expect(await within(runs).findByText('run-older')).toBeInTheDocument();

    const queue = screen.getByRole('table', { name: 'Hàng đợi request' });
    const dead = within(queue).getByText('req-dead').closest('tr')!;
    expect(dead).toHaveTextContent('attempts_exhausted');
    expect(dead).toHaveTextContent('3');

    fireEvent.click(screen.getByRole('button', { name: 'Trạng thái run' }));
    fireEvent.click(await screen.findByRole('option', { name: /^failed/ }));
    await waitFor(() => expect(stub.callsTo('/api/v1/admin/runs').some((call) => call.url.includes('status=failed'))).toBe(true));
    await waitFor(() => expect(screen.queryByText('run-traced')).not.toBeInTheDocument());
  });

  it('Phê duyệt: loại, trạng thái (kể cả hết hạn), người quyết định', async () => {
    stubFetch(adminHandler);
    renderAdmin();
    openTab('Phê duyệt');
    const table = await screen.findByRole('table', { name: 'Phê duyệt' });
    const approved = within(table).getByText('run-1:proposal').closest('tr')!;
    expect(approved).toHaveTextContent('Effect của Template');
    expect(approved).toHaveTextContent('Đã duyệt');
    expect(approved).toHaveTextContent('Duyệt');
    const expired = within(table).getByText('run-2:step:1').closest('tr')!;
    expect(expired).toHaveTextContent('Duyệt một bước');
    expect(expired).toHaveTextContent('Hết hạn');
    expect(expired).toHaveTextContent('Chưa quyết định');
  });

  it('Kết nối: truy cập được / không truy cập được, drift hiện rõ, lời gọi gần đây', async () => {
    stubFetch(adminHandler);
    renderAdmin();
    openTab('Kết nối (MCP)');
    const servers = await screen.findByRole('table', { name: 'MCP server' });
    expect(within(servers).getByText('http://127.0.0.1:8765').closest('tr')).toHaveTextContent('Truy cập được');
    const down = within(servers).getByText('https://mcp.example.test').closest('tr')!;
    expect(down).toHaveTextContent('Không truy cập được');
    expect(down).toHaveTextContent('timeout');
    expect(down).toHaveTextContent('kết quả cache');
    const tools = screen.getByRole('table', { name: 'Tool MCP' });
    expect(within(tools).getByText('ticket_lookup').closest('tr')).toHaveTextContent('Khớp manifest');
    // Spec 022: giới hạn đang áp theo connector.
    expect(within(tools).getByText('ticket_lookup').closest('tr')).toHaveTextContent('20000 · 1000000 B · 20s');
    const drifted = within(tools).getByText('other_lookup').closest('tr')!;
    expect(drifted).toHaveTextContent('Lệch (drift)');
    expect(drifted).toHaveTextContent('inputSchema khác bản đã pin');
    expect(within(tools).getByText('kb-researcher')).toBeInTheDocument();
    const calls = screen.getByRole('table', { name: 'Lời gọi gần đây (audit tool_call)' });
    expect(calls).toHaveTextContent('timeout');
    expect(calls).toHaveTextContent('20000 ms');
  });

  it('Audit: tìm theo action/actor và kết quả', async () => {
    const stub = stubFetch(adminHandler);
    renderAdmin();
    openTab('Audit');
    const table = await screen.findByRole('table', { name: 'Audit' });
    expect(table).toHaveTextContent('authorization:admin.view');
    expect(table).toHaveTextContent('viewer_denied');
    fireEvent.change(screen.getByLabelText('Action'), { target: { value: 'admin.view' } });
    fireEvent.change(screen.getByLabelText('Actor'), { target: { value: 'user-sample-manager' } });
    fireEvent.click(screen.getByRole('button', { name: 'Tìm' }));
    await waitFor(() => expect(stub.callsTo('/api/v1/admin/audit').some((call) =>
      call.url.includes('action=admin.view') && call.url.includes('actor_id=user-sample-manager'))).toBe(true));
    fireEvent.click(screen.getByRole('button', { name: 'Kết quả' }));
    fireEvent.click(await screen.findByRole('option', { name: /^deny/ }));
    await waitFor(() => expect(stub.callsTo('/api/v1/admin/audit').some((call) => call.url.includes('decision=deny'))).toBe(true));
  });

  it('Template: danh sách version và diff theo file/trường, không có giá trị', async () => {
    const stub = stubFetch(adminHandler);
    renderAdmin();
    openTab('Template');
    const versions = await screen.findByRole('table', { name: 'Version' });
    expect(within(versions).getByText('Hiện hành')).toBeInTheDocument();
    expect(versions).toHaveTextContent('agent-editor');
    const diff = await screen.findByRole('list', { name: 'So sánh hai version' });
    expect(diff).toHaveTextContent('agents/sample-orchestrator.yaml');
    expect(diff).toHaveTextContent('instructions');
    expect(diff).toHaveTextContent('fixtures/new.json');
    expect(stub.callsTo('/api/v1/admin/template-versions/diff')[0].url).toContain('from_version=1&to_version=2');
  });

  it('Role & quyền: bảng role — chip người/agent thay badge quyền', async () => {
    stubFetch(adminHandler);
    renderAdmin();
    openTab('Role & quyền');
    const table = await screen.findByRole('table', { name: 'Role & quyền của org' });
    expect(within(table).getByText('org-admin')).toBeInTheDocument();
    // Cột "Gán cho người"/"Gán cho agent" hiện chip tên; hover chip ra ID.
    expect(within(table).getByText('Quản trị org mẫu')).toBeInTheDocument();
    expect(within(table).getByText('Điều phối kho')).toBeInTheDocument();
    expect(within(table).getByText('Điều phối kho')).toHaveAttribute('title', 'sample-orchestrator');
    // Không còn badge "action → resource" trong bảng.
    expect(within(table).queryByText('role.manage → org:org-sample')).not.toBeInTheDocument();
    const reviewerRow = within(table).getByText('reviewer').closest('tr')!;
    expect(within(reviewerRow).getAllByText('ops-manager').length).toBeGreaterThan(0); // reports_to của reviewer
    // Bảng chỉ đọc: chip không có nút gỡ.
    expect(within(table).queryByRole('button', { name: /Gỡ/ })).not.toBeInTheDocument();
    expect(screen.getByText('Bạn có quyền quản trị role (role.manage): tạo, sửa, xóa role, quyền và gán người/agent.'))
      .toBeInTheDocument();
    expect(screen.getByRole('button', { name: '+ Tạo role' })).toBeInTheDocument();
  });

  it('Role & quyền: tạo role — khối "Thêm quyền" (chọn action có mô tả → resource → Thêm), POST kèm gán', async () => {
    const stub = stubFetch(adminHandler);
    renderAdmin();
    openTab('Role & quyền');
    fireEvent.click(await screen.findByRole('button', { name: '+ Tạo role' }));
    fireEvent.change(screen.getByLabelText('Role ID'), { target: { value: 'role-moi' } });
    fireEvent.change(screen.getByLabelText('Chức danh'), { target: { value: 'Role mới' } });
    // Khối thêm quyền: chọn action → mô tả hiện ngay dưới khối.
    fireEvent.click(screen.getByRole('button', { name: 'Action' }));
    fireEvent.click(await screen.findByRole('option', { name: 'Xem agent (agent.read)' }));
    expect(await screen.findByText('Xem hồ sơ, trạng thái và công việc của agent này.')).toBeInTheDocument();
    // Chưa có resource → nút Thêm khóa; resource sai tiền tố cũng khóa.
    const addPermission = screen.getAllByRole('button', { name: 'Thêm' })[0];
    expect(addPermission).toBeDisabled();
    fireEvent.change(screen.getByLabelText('Resource'), { target: { value: 'tool:read_metrics' } });
    expect(addPermission).toBeDisabled();
    fireEvent.change(screen.getByLabelText('Resource'), { target: { value: 'agent:stock-analyst' } });
    expect(addPermission).toBeEnabled();
    fireEvent.click(addPermission);
    // Dòng quyền: nhãn action + resource đọc được (agent có tên hiển thị); hover ra mô tả đầy đủ.
    const line = await screen.findByText('Phân tích tồn kho (agent:stock-analyst)');
    expect(line.parentElement).toHaveAttribute('title', expect.stringContaining('Xem hồ sơ, trạng thái'));
    fireEvent.click(screen.getByRole('button', { name: 'Lưu' }));
    await waitFor(() => expect(stub.callsTo('/api/v1/admin/roles').some((call) => call.method === 'POST')).toBe(true));
    const posted = stub.callsTo('/api/v1/admin/roles').find((call) => call.method === 'POST')!;
    expect(posted.body).toMatchObject({ role_id: 'role-moi', title: 'Role mới', expected_template_version: 2,
      permissions: [{ action: 'agent.read', resource: 'agent:stock-analyst' }],
      people: [], agents: [], agent_moves: {} });
    expect(await screen.findByRole('status')).toHaveTextContent('v3');
  });

  it('Role & quyền: sửa role — quyền chỉ gỡ được trên dòng, PUT giữ gán người/agent', async () => {
    const stub = stubFetch(adminHandler);
    renderAdmin();
    openTab('Role & quyền');
    const table = await screen.findByRole('table', { name: 'Role & quyền của org' });
    fireEvent.click(within(within(table).getByText('reviewer').closest('tr')!).getByRole('button', { name: 'Sửa' }));
    // Dòng quyền: nhãn action + resource đọc được (text tách span nên soi từng phần).
    expect(await screen.findByText('Đọc nguồn')).toBeInTheDocument();
    expect(screen.getByText('tool:read_metrics')).toBeInTheDocument();
    // Không còn dropdown/input sửa trên từng dòng quyền (chỉ có khối "Thêm quyền" ở cuối).
    expect(screen.queryByLabelText(/^Action \d/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Gỡ quyền 1' }));
    expect(screen.queryByText('Đọc nguồn')).not.toBeInTheDocument();
    expect(screen.getByText('Role chưa có quyền nào.')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Lưu' }));
    await waitFor(() => expect(stub.callsTo('/api/v1/admin/roles/reviewer').some((call) => call.method === 'PUT')).toBe(true));
    const put = stub.callsTo('/api/v1/admin/roles/reviewer').find((call) => call.method === 'PUT')!;
    expect(put.body).toMatchObject({ title: 'Chuyên viên rà soát', expected_template_version: 2,
      permissions: [], people: ['user-sample-reviewer-1'], agents: [], agent_moves: {} });
  });

  it('Role & quyền: gán/gỡ người trong modal', async () => {
    const stub = stubFetch(adminHandler);
    renderAdmin();
    openTab('Role & quyền');
    const table = await screen.findByRole('table', { name: 'Role & quyền của org' });
    fireEvent.click(within(within(table).getByText('org-admin').closest('tr')!).getByRole('button', { name: 'Sửa' }));
    const peopleFieldset = screen.getByLabelText('Chọn người để gán').closest('fieldset')!;
    // Gỡ chip người giữ role (bảng phía sau vẫn còn chip nên soi trong fieldset của modal).
    fireEvent.click(await screen.findByRole('button', { name: 'Gỡ khỏi role Quản trị org mẫu' }));
    expect(within(peopleFieldset).queryByText('Quản trị org mẫu')).not.toBeInTheDocument();
    // Gán người khác từ danh sách người active của org.
    fireEvent.click(within(peopleFieldset).getByRole('button', { name: 'Chọn người để gán' }));
    fireEvent.click(await screen.findByRole('option', { name: 'Trưởng vận hành kho · user-sample-manager' }));
    fireEvent.click(within(peopleFieldset).getByRole('button', { name: 'Thêm' }));
    expect(within(peopleFieldset).getByText('Trưởng vận hành kho')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Lưu' }));
    await waitFor(() => expect(stub.callsTo('/api/v1/admin/roles/org-admin').some((call) => call.method === 'PUT')).toBe(true));
    const put = stub.callsTo('/api/v1/admin/roles/org-admin').find((call) => call.method === 'PUT')!;
    expect(put.body).toMatchObject({ people: ['user-sample-manager'] });
  });

  it('Role & quyền: gán agent là chuyển supervisor; gỡ agent bắt chọn role đích', async () => {
    const stub = stubFetch(adminHandler);
    renderAdmin();
    openTab('Role & quyền');
    const table = await screen.findByRole('table', { name: 'Role & quyền của org' });
    // Row của ops-manager: role_id trùng giá trị reports_to của reviewer nên chọn qua chip agent.
    const opsRow = within(table).getAllByText('ops-manager').map((el) => el.closest('tr')!)
      .find((tr) => within(tr).queryByText('Điều phối kho'))!;
    fireEvent.click(within(opsRow).getByRole('button', { name: 'Sửa' }));
    // Thêm agent vào role: chip xuất hiện.
    fireEvent.click(await screen.findByRole('button', { name: 'Chọn agent để gán' }));
    fireEvent.click(await screen.findByRole('option', { name: 'Phân tích tồn kho · stock-analyst' }));
    const agentsFieldset = screen.getByLabelText('Chọn agent để gán').closest('fieldset')!;
    fireEvent.click(within(agentsFieldset).getByRole('button', { name: 'Thêm' }));
    expect(within(agentsFieldset).getByText('Phân tích tồn kho')).toBeInTheDocument();
    // Gỡ agent đang thuộc role → hiện chọn role giám sát đích (mỗi agent đúng một role giám sát).
    fireEvent.click(within(agentsFieldset).getByRole('button', { name: 'Gỡ agent khỏi role Điều phối kho' }));
    const moveGroup = screen.getByRole('group', { name: /cần một role giám sát mới/ });
    fireEvent.click(within(moveGroup).getByRole('button', { name: 'Role đích' }));
    fireEvent.click(await screen.findByRole('option', { name: 'Quản trị org · org-admin' }));
    fireEvent.click(within(moveGroup).getByRole('button', { name: 'Chuyển & gỡ' }));
    expect(within(agentsFieldset).queryByText('Điều phối kho')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Lưu' }));
    await waitFor(() => expect(stub.callsTo('/api/v1/admin/roles/ops-manager').some((call) => call.method === 'PUT')).toBe(true));
    const put = stub.callsTo('/api/v1/admin/roles/ops-manager').find((call) => call.method === 'PUT')!;
    expect(put.body).toMatchObject({ agents: ['stock-analyst'], agent_moves: { 'sample-orchestrator': 'org-admin' } });
  });

  it('Role & quyền: xóa role qua hộp thoại xác nhận — DELETE kèm expected_template_version', async () => {
    const stub = stubFetch(adminHandler);
    renderAdmin();
    openTab('Role & quyền');
    const table = await screen.findByRole('table', { name: 'Role & quyền của org' });
    fireEvent.click(within(within(table).getByText('reviewer').closest('tr')!).getByRole('button', { name: 'Xóa' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Xóa role' }));
    await waitFor(() => {
      const deleted = stub.callsTo('/api/v1/admin/roles/reviewer').find((call) => call.method === 'DELETE');
      expect(deleted?.url).toContain('expected_template_version=2');
    });
  });

  it('Role & quyền: không có role.manage thì chỉ đọc, không hiện nút tạo/sửa/xóa', async () => {
    stubFetch((url) => {
      if (url.includes('/api/v1/admin/roles')) {
        return jsonResponse({ ...ROLES, can_manage: false });
      }
      return adminHandler(url);
    });
    renderAdmin();
    openTab('Role & quyền');
    expect(await screen.findByRole('table', { name: 'Role & quyền của org' })).toBeInTheDocument();
    expect(screen.getByText('Chỉ đọc: cần quyền role.manage để sửa role và quyền.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '+ Tạo role' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Sửa' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Xóa' })).not.toBeInTheDocument();
  });
});

function AccessProbe({ devUser }: { devUser: string }) {
  return <p>{useAdminAccess(devUser) ? 'có quyền' : 'không quyền'}</p>;
}

describe('mục Quản trị trong sidebar', () => {
  it('useAdminAccess: 200 → hiện, 403 → ẩn', async () => {
    stubFetch((url) => url.includes('/admin/overview') ? jsonResponse(OVERVIEW) : undefined);
    const { unmount } = render(<AccessProbe devUser={ADMIN} />);
    expect(await screen.findByText('có quyền')).toBeInTheDocument();
    unmount();
    stubFetch((url) => url.includes('/admin/overview') ? errorResponse(403, 'forbidden', 'viewer_denied') : undefined);
    render(<AccessProbe devUser="user-sample-manager" />);
    await waitFor(() => expect(screen.getByText('không quyền')).toBeInTheDocument());
  });

  it('Sidebar chỉ có "Quản trị" khi showAdmin', () => {
    const props = {
      currentPage: 'workspace' as const, onSelectPage: vi.fn(), currentPersona: DEV_PERSONAS[ADMIN], onSelectPersona: vi.fn(),
      onLogout: vi.fn(), personas: DEV_PERSONAS, pendingTaskCount: 0, agents: [], conversations: [], conversationsLoading: false,
      conversationsError: null, onReloadConversations: vi.fn(), onNewConversation: vi.fn(), onSelectConversation: vi.fn(),
      isMobileOpen: false, onCloseMobile: vi.fn(),
    };
    const { rerender } = render(<MemoryRouter><Sidebar {...props} /></MemoryRouter>);
    expect(screen.queryByRole('button', { name: 'Quản trị' })).not.toBeInTheDocument();
    rerender(<MemoryRouter><Sidebar {...props} showAdmin /></MemoryRouter>);
    fireEvent.click(screen.getByRole('button', { name: 'Quản trị' }));
    expect(props.onSelectPage).toHaveBeenCalledWith('admin');
  });
});
