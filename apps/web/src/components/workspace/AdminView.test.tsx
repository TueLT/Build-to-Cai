import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { AdminOverviewPage, AdminView, PermissionGroups, useAdminAccess } from './AdminView';
import { announceTemplateVersion } from './templateVersionSync';
import { Sidebar } from './Sidebar';
import { DEV_PERSONAS } from '../../api/identities';
import { WithDirectory } from '../../test/fixtures';
import { Toaster } from '../common/Toaster';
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
const ROLES = {
  org_id: 'org-sample', template_version: 2, can_manage: true,
  roles: [
    { role_id: 'org-admin', title: 'Quản trị org', responsibilities: 'Toàn quyền để kiểm thử', reports_to: null,
      permissions: [{ action: 'admin.view', resource: 'org:org-sample' }, { action: 'role.manage', resource: 'org:org-sample' }] },
    { role_id: 'reviewer', title: 'Chuyên viên rà soát', responsibilities: '', reports_to: 'ops-manager',
      permissions: [{ action: 'source.read', resource: 'tool:metrics_query' }] },
  ],
};

const RECEIPT = { role_id: 'role-moi', template_version: 3, digest: 'sha256:cccccccccccccccccccccccccccccccc' };

/** Ma trận tổng hợp theo contract `/api/v1/admin/role-connector-policy` (Spec 069). */
const POLICY = {
  org_id: 'org-sample', template_version: 2, can_manage: true,
  columns: [
    { key: 'google:calendar', label: 'Google Calendar', kind: 'google', product: 'calendar', tool_ids: ['calendar_list_events', 'calendar_create_event'] },
    { key: 'directory:servicedesk', label: 'servicedesk', kind: 'other', product: null, tool_ids: ['ticket_lookup'] },
  ],
  roles: [
    { role_id: 'org-admin', title: 'Quản trị org', levels: {} },
    { role_id: 'reviewer', title: 'Chuyên viên rà soát', levels: { 'google:calendar': 'read' } },
  ],
  agents: [
    { agent_id: 'sample-orchestrator', cells: {} },
    { agent_id: 'kb-researcher', cells: { 'directory:servicedesk': { access: 'read', capped: false },
      'google:calendar': { access: 'write', capped: false } } },
  ],
};

function query(url: string) {
  return new URL(url, 'http://test').searchParams;
}

let llmFeedbackEmpty = false;

function adminHandler(url: string, init?: RequestInit) {
  if (url.includes('/api/v1/admin/overview')) return jsonResponse(OVERVIEW);
  if (url.includes('/api/v1/admin/llm-metrics') || url.includes('/api/v1/admin/cost-metrics') || url.includes('/api/v1/admin/feedback-metrics')) {
    const params = new URL(url, 'http://test').searchParams;
    const buckets = Array.from({ length: 28 }, (_, i) => new Date(Date.parse('2026-10-01T00:00:00Z') + i * 6 * 3600_000).toISOString());
    const base = { state: 'ok', error_type: null, truncated: false, window_start: buckets[0], generated_at: T0, range: params.get('range') ?? '7d', bucket_hours: 6, buckets };
    if (url.includes('feedback-metrics')) {
      return jsonResponse({ ...base, series: llmFeedbackEmpty ? [] : [{ key: 'correctness', count: buckets.map((_, i) => (i === 3 ? 2 : 0)), avg: buckets.map((_, i) => (i === 3 ? 0.5 : null)) }] });
    }
    const make = (key: string) => ({ key, calls: buckets.map((_, i) => (i % 4 === 0 ? 5 : 0)), errors: buckets.map((_, i) => (i === 8 ? 1 : 0)),
      prompt_tokens: buckets.map((_, i) => (i % 4 === 0 ? 1000 : 0)), completion_tokens: buckets.map((_, i) => (i % 4 === 0 ? 200 : 0)),
      cost_usd: buckets.map((_, i) => (i % 4 === 0 ? 0.02 : 0)), p50_ms: buckets.map((_, i) => (i % 4 === 0 ? 1500 : null)), p99_ms: buckets.map((_, i) => (i % 4 === 0 ? 4000 : null)) });
    return jsonResponse({ ...base, group_by: params.get('group_by') ?? 'none', series: params.get('group_by') === 'model' ? [make('gpt-a'), make('gpt-b')] : [make('all')] });
  }
  if (url.includes('/api/v1/admin/traces')) {
    return jsonResponse({ state: 'ok', error_type: null, truncated: false, window_start: T0, generated_at: T0, range: '7d', total: 3, matched: 2, traces: [
      { trace_id: 'tr-1', run_id: 'run-traced', agent_id: 'A01', initiator_id: 'u-1', run_status: 'succeeded', name: 'orchestrator', state: 'ok', started_at: T0,
        duration_ms: 2500, total_tokens: 1500, total_cost_usd: 0.0123, trace_url: null },
      { trace_id: 'tr-2', run_id: 'run-bad', agent_id: 'A02', initiator_id: null, run_status: 'failed', name: 'orchestrator', state: 'error', started_at: T0,
        duration_ms: null, total_tokens: 0, total_cost_usd: null, trace_url: null },
      { trace_id: 'tr-3', run_id: null, agent_id: null, initiator_id: null, run_status: null, name: 'langsmith-only', state: 'ok', started_at: T0,
        duration_ms: 1000, total_tokens: 5, total_cost_usd: null, trace_url: 'https://smith.example/t/tr-3' }] });
  }
  if (url.includes('/api/v1/admin/run-metrics')) {
    const grouped = new URL(url, 'http://test').searchParams.get('group_by') === 'agent';
    const buckets = Array.from({ length: 28 }, (_, i) => new Date(Date.parse('2026-10-01T00:00:00Z') + i * 6 * 3600_000).toISOString());
    const make = (key: string, scale: number) => ({
      key, runs: buckets.map((_, i) => (i % 5 === 0 ? 4 * scale : 0)), success: buckets.map((_, i) => (i % 5 === 0 ? 3 * scale : 0)),
      error: buckets.map((_, i) => (i === 10 ? scale : 0)), p50_ms: buckets.map((_, i) => (i % 5 === 0 ? 2000 : null)),
      p99_ms: buckets.map((_, i) => (i % 5 === 0 ? 9000 : null)), tool_calls: buckets.map((_, i) => (i % 5 === 0 ? 7 * scale : 0)),
      tool_errors: buckets.map((_, i) => (i === 10 ? scale : 0)),
    });
    return jsonResponse({ window_start: buckets[0], generated_at: T0, range: '7d', group_by: grouped ? 'agent' : 'none', bucket_hours: 6, buckets,
      series: grouped ? [make('sample-orchestrator', 2), make('stock-analyst', 1)] : [make('all', 1)] });
  }
  if (url.includes('/api/v1/admin/agent-stats')) {
    return jsonResponse({ window_start: T0, generated_at: T0, hourly: Array(24).fill(0).map((_, i) => (i === 23 ? 5 : i === 10 ? 3 : 0)),
      hourly_failed: Array(24).fill(0).map((_, i) => (i === 10 ? 1 : 0)),
      agents: [
        { agent_id: 'sample-orchestrator', runs: 6, succeeded: 5, failed: 1, waiting_approvals: 2, p50_duration_ms: 4200, hourly: Array(24).fill(0).map((_, i) => (i === 23 ? 4 : i === 10 ? 2 : 0)) },
        { agent_id: 'stock-analyst', runs: 2, succeeded: 2, failed: 0, waiting_approvals: 0, p50_duration_ms: 900, hourly: Array(24).fill(0).map((_, i) => (i === 23 ? 1 : i === 10 ? 1 : 0)) },
      ] });
  }
  if (url.includes('/api/v1/template-changes')) return jsonResponse({ items: [{ proposal_id: 'p1' }, { proposal_id: 'p2' }] });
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
  if (url.includes('/api/v1/admin/role-connector-policy')) {
    return (init?.method ?? 'GET') === 'PUT' ? jsonResponse({ template_version: 3, digest: 'sha256:dd' }) : jsonResponse(POLICY);
  }
  if (url.includes('/api/v1/admin/roles')) {
    const method = init?.method ?? 'GET';
    if (method === 'POST' || method === 'PUT' || method === 'DELETE') return jsonResponse(RECEIPT);
    return jsonResponse(ROLES);
  }
  return undefined;
}

const openTemplate = vi.fn();

function renderAdmin() {
  // Thông báo "Đã lưu…" là thông báo đẩy (common/Toaster) nằm ngoài trang, gắn kèm như ở main.tsx.
  render(<MemoryRouter><WithDirectory><AdminView devUser={ADMIN} onOpenTemplate={openTemplate} /><Toaster /></WithDirectory></MemoryRouter>);
}

/** Tổng quan và Template là mục riêng ở thanh bên (trang riêng), không còn là tab của Quản trị. */
function renderOverview() {
  render(<MemoryRouter><WithDirectory><AdminOverviewPage devUser={ADMIN} /></WithDirectory></MemoryRouter>);
}

/** Ô ma trận sửa được là Dropdown chung: mở nút của ô rồi chọn mức theo nhãn trong menu. */
const MATRIX_OPTION: Record<string, string> = { unset: 'Không giới hạn', blocked: 'Chặn', read: 'Đọc', write: 'Đọc · ghi' };
function pickCell(matrix: HTMLElement, name: string, state: string) {
  fireEvent.click(within(matrix).getByRole('button', { name }));
  fireEvent.click(within(matrix).getByRole('option', { name: MATRIX_OPTION[state] }));
}

/** Tab Role & quyền mở ở chế độ Ma trận; các test bảng role chuyển sang Danh sách. */
async function openRoleList() {
  openTab('Role & quyền');
  fireEvent.click(await screen.findByRole('button', { name: 'Danh sách' }));
}

function openTab(name: string) {
  fireEvent.click(screen.getByRole('tab', { name }));
}

describe('AdminView', () => {
  it('Spec 065 §8: tab "Yêu cầu sửa Template" (Spec 058) đã tháo, không đọc /template-changes', async () => {
    const stub = stubFetch(adminHandler);
    renderAdmin();
    expect(await screen.findByRole('tab', { name: 'Lượt chạy & hàng đợi' })).toBeInTheDocument();
    expect(screen.queryByRole('tab', { name: /Yêu cầu sửa Template/ })).not.toBeInTheDocument();
    expect(stub.callsTo('/api/v1/template-changes')).toHaveLength(0);
  });

  it('Tổng quan: chia 3 cột, mỗi chỉ số ghi rõ "hiện tại" hay "24 giờ gần nhất", tracing tắt, link trace có cấu hình', async () => {
    const stub = stubFetch(adminHandler);
    renderOverview();
    const runsColumn = await screen.findByRole('region', { name: 'Lượt chạy' });
    const running = within(runsColumn).getByRole('region', { name: 'Lượt chạy đang diễn ra' });
    expect(running).toHaveTextContent('2');
    expect(running).toHaveTextContent('Hiện tại');
    expect(within(runsColumn).getByRole('region', { name: 'Lượt chạy đang chờ' })).toHaveTextContent('3');
    const failed = within(runsColumn).getByRole('region', { name: 'Lượt chạy lỗi' });
    expect(failed).toHaveTextContent('1');
    expect(failed).toHaveTextContent('24 giờ gần nhất');
    const approvalsColumn = screen.getByRole('region', { name: 'Phê duyệt & hàng đợi' });
    expect(within(approvalsColumn).getByRole('region', { name: 'Phê duyệt đang chờ' })).toHaveTextContent('4');
    expect(within(approvalsColumn).getByRole('region', { name: 'Phê duyệt hết hạn' })).toBeInTheDocument();
    expect(within(approvalsColumn).getByRole('region', { name: 'Yêu cầu không xử lý được' })).toHaveTextContent('1');
    const systemColumn = screen.getByRole('region', { name: 'Tool & hệ thống' });
    expect(within(systemColumn).getByRole('region', { name: 'Lỗi khi gọi tool' })).toHaveTextContent('5');
    expect(within(systemColumn).getByText('Tắt (không gửi dữ liệu ra ngoài)')).toBeInTheDocument();
    expect(within(systemColumn).getByText('Có (CAI_TRACE_URL_TEMPLATE)')).toBeInTheDocument();
    expect(within(runsColumn).queryByRole('region', { name: 'Lỗi khi gọi tool' })).not.toBeInTheDocument();
    expect(stub.callsTo('/api/v1/admin/overview')[0].headers['X-Dev-User']).toBe(ADMIN);
  });

  it('Spec 093: "Cần chú ý" ẩn khi rỗng; mục tài liệu của space mở tab Spaces, mục của org gốc và kết nối mở trang Kết nối', async () => {
    stubFetch(adminHandler);
    renderOverview();
    await screen.findByRole('region', { name: 'Lượt chạy' });
    expect(screen.queryByRole('region', { name: 'Cần chú ý' })).not.toBeInTheDocument();
  });

  it('Spec 093: "Cần chú ý" liệt kê tài liệu chưa nạp và kết nối cần kết nối lại, bấm thì mở đúng chỗ sửa', async () => {
    const attention = [
      { kind: 'documents_not_loaded', org_id: 'org-sample-lop-a', name: 'Lớp A', detail: 'google_reauth_required', hint: 'x', pending: 3, total: 7 },
      { kind: 'documents_not_loaded', org_id: OVERVIEW.org_id, name: 'Org gốc', detail: null, hint: null, pending: 1, total: 1 },
      { kind: 'connection_needs_reconnect', org_id: OVERVIEW.org_id, name: 'Google Drive và Sheets', detail: 'reauth_required', hint: 'x', pending: null, total: null },
    ];
    stubFetch((url, init) => (url.includes('/admin/overview') ? jsonResponse({ ...OVERVIEW, attention }) : adminHandler(url, init)));
    const seen: { path: string; tab?: string }[] = [];
    function Where() {
      const location = useLocation();
      seen.push({ path: location.pathname, tab: (location.state as { adminTab?: string } | null)?.adminTab });
      return null;
    }
    render(<MemoryRouter><WithDirectory><AdminOverviewPage devUser={ADMIN} /><Where /></WithDirectory></MemoryRouter>);
    const box = await screen.findByRole('region', { name: 'Cần chú ý' });
    const items = within(box).getAllByRole('listitem');
    expect(items[0]).toHaveTextContent('Lớp A: 3/7 corpus tài liệu chưa nạp');
    expect(items[0]).toHaveTextContent('Kết nối Google của tổ chức hết hạn');
    expect(items[1]).toHaveTextContent('Org gốc: 1/1 corpus tài liệu chưa nạp');
    expect(items[1]).toHaveTextContent('Đang tự nạp.');
    expect(items[2]).toHaveTextContent('Google Drive và Sheets: kết nối hết hạn');
    expect(within(items[1]).getByRole('button', { name: 'Mở trang Kết nối' })).toBeInTheDocument();
    fireEvent.click(within(items[0]).getByRole('button', { name: 'Mở Spaces' }));
    expect(seen.at(-1)).toEqual({ path: '/admin', tab: 'spaces' });
    fireEvent.click(within(items[2]).getByRole('button', { name: 'Mở trang Kết nối' }));
    expect(seen.at(-1)).toEqual({ path: '/settings/connectors', tab: undefined });
  });

  it('Tổng quan như mock: biểu đồ lượt chạy 24 giờ (cột đỏ là giờ có lỗi) và thẻ Template hiện hành', async () => {
    stubFetch(adminHandler);
    renderOverview();
    const chart = await screen.findByRole('region', { name: 'Lượt chạy 24 giờ gần nhất' });
    expect(await within(chart).findByText('tổng 8 · lỗi 1')).toBeInTheDocument();
    expect(within(chart).getByRole('img', { name: /tổng 8, lỗi 1/ })).toBeInTheDocument();
    const card = screen.getByRole('region', { name: 'Template hiện hành' });
    expect(await within(card).findByText('_sample · v2')).toBeInTheDocument();
    // Spec 065 §8 (sửa đổi 12/10/2026, F8): UI yêu cầu sửa Template của Spec 058 đã tháo → không còn bộ đếm.
    expect(within(card).queryByText('Yêu cầu sửa chờ duyệt')).not.toBeInTheDocument();
  });

  it('Tổng quan: không có quyền đọc số liệu theo giờ thì ghi chú, các cột số liệu vẫn hiện', async () => {
    stubFetch((url, init) => (url.includes('/admin/agent-stats') ? errorResponse(403, 'forbidden', 'viewer_denied') : adminHandler(url, init)));
    renderOverview();
    expect(await screen.findByText('Không tải được số liệu theo giờ.')).toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'Lượt chạy' })).toBeInTheDocument();
  });

  it('403 hiện lỗi quyền, không có dữ liệu', async () => {
    stubFetch((url) => url.includes('/admin/') ? errorResponse(403, 'forbidden', 'viewer_denied') : undefined);
    renderOverview();
    expect(await screen.findByRole('alert')).toHaveTextContent('Bạn chưa có quyền làm việc này');
  });

  it('Runs & hàng đợi: link "Mở trace" chỉ khi có trace_url, lọc trạng thái, tải thêm, dead letter', async () => {
    const stub = stubFetch(adminHandler);
    renderAdmin();
    openTab('Lượt chạy & hàng đợi');
    const runs = await screen.findByRole('table', { name: 'Lượt chạy' });
    const traced = within(runs).getByText('run-traced').closest('tr')!;
    expect(within(traced).getByRole('link', { name: 'Mở trace' })).toHaveAttribute('href', 'https://trace.example.test/r/run-traced');
    const plain = within(runs).getByText('run-plain').closest('tr')!;
    expect(within(plain).queryByRole('link')).not.toBeInTheDocument();
    // Mã lỗi hiện thành lý do đọc được, mã gốc ở tooltip.
    expect(within(plain).getByTitle('loop_budget_exceeded')).toHaveTextContent('Vượt số vòng xử lý cho phép');

    fireEvent.click((await screen.findAllByRole('button', { name: 'Tải thêm' }))[0]);
    expect(await within(runs).findByText('run-older')).toBeInTheDocument();

    const queue = screen.getByRole('table', { name: 'Hàng đợi request' });
    const dead = within(queue).getByText('req-dead').closest('tr')!;
    expect(within(dead).getByTitle('attempts_exhausted')).toHaveTextContent('Đã thử lại hết số lần cho phép');
    expect(dead).toHaveTextContent('3');

    fireEvent.click(screen.getByRole('button', { name: /^Trạng\ thái\ lượt\ chạy(: |$)/ }));
    fireEvent.click(await screen.findByRole('option', { name: 'Thất bại' }));
    await waitFor(() => expect(stub.callsTo('/api/v1/admin/runs').some((call) => call.url.includes('status=failed'))).toBe(true));
    await waitFor(() => expect(screen.queryByText('run-traced')).not.toBeInTheDocument());
  });

  const TRACE = {
    run_id: 'run-traced', trace_id: 'tr-1', state: 'ok', total_ms: 5000, total_tokens: 1234, truncated: false,
    spans: [
      { span_id: 's1', parent_span_id: null, depth: 0, name: 'A01 Quản lý đội xe', kind: 'agent', status: 'ok', offset_ms: 0, duration_ms: 5000, tokens: null, error_code: null },
      { span_id: 's2', parent_span_id: 's1', depth: 1, name: 'openai.responses', kind: 'model', status: 'ok', offset_ms: 0, duration_ms: 2000, tokens: 1234, error_code: null },
      { span_id: 's3', parent_span_id: 's1', depth: 1, name: 'tool:fleet_db.query', kind: 'tool', status: 'error', offset_ms: 2000, duration_ms: 3000, tokens: null, error_code: 'TimeoutError' },
    ],
  };

  function traceHandler(body: unknown) {
    return (url: string, init?: RequestInit) => (/\/runs\/[^/]+\/trace/.test(url) ? jsonResponse(body) : adminHandler(url, init));
  }

  it('Runs: bấm mã lượt chạy mở ngăn các bước (chỉ cấu trúc), có nút mở LangSmith khi có link', async () => {
    const stub = stubFetch(traceHandler(TRACE));
    renderAdmin();
    openTab('Lượt chạy & hàng đợi');
    fireEvent.click(await screen.findByRole('button', { name: 'Xem các bước của lượt chạy run-traced' }));
    const dialog = await screen.findByRole('dialog');
    expect(await within(dialog).findByText('A01 Quản lý đội xe')).toBeInTheDocument();
    expect(stub.callsTo('/api/v1/admin/runs/run-traced/trace')[0].headers['X-Dev-User']).toBe(ADMIN);
    const tree = within(dialog).getByRole('tree', { name: 'Các bước của lượt chạy' });
    expect(within(tree).getAllByRole('treeitem')).toHaveLength(3);
    expect(within(tree).getByText('tool:fleet_db.query')).toBeInTheDocument();
    expect(within(tree).getByText('TimeoutError')).toBeInTheDocument();
    expect(within(dialog).getByText('1.234')).toBeInTheDocument();
    expect(within(dialog).getByText(/Chỉ hiện cấu trúc/)).toBeInTheDocument();
    expect(within(dialog).getByRole('link', { name: 'Mở trong LangSmith' })).toHaveAttribute('href', 'https://trace.example.test/r/run-traced');
    fireEvent.click(within(dialog).getByRole('button', { name: /Đóng/ }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('Runs: bấm vào cả dòng mở ngăn các bước (có ô Trạng thái của run), Esc đóng ngăn', async () => {
    stubFetch(traceHandler(TRACE));
    renderAdmin();
    openTab('Lượt chạy & hàng đợi');
    const runs = await screen.findByRole('table', { name: 'Lượt chạy' });
    fireEvent.click(within(runs).getByTitle('loop_budget_exceeded').closest('tr')!);
    const dialog = await screen.findByRole('dialog');
    await within(dialog).findByText('A01 Quản lý đội xe');
    expect(within(dialog).getByText('Trạng thái')).toBeInTheDocument();
    expect(within(dialog).getByText('failed')).toBeInTheDocument();
    fireEvent.keyDown(document, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('Ngăn trace: thu/mở nhánh, lọc theo loại và chỉ bước lỗi, bấm bước xem chi tiết', async () => {
    const nested = { ...TRACE, spans: [
      TRACE.spans[0],
      { span_id: 'd1', parent_span_id: 's1', depth: 1, name: 'delegation:abc', kind: 'assignment', status: 'ok', offset_ms: 100, duration_ms: 4000, tokens: null, error_code: null },
      { span_id: 'd2', parent_span_id: 'd1', depth: 2, name: 'A02 Tình trạng xe', kind: 'agent', status: 'ok', offset_ms: 200, duration_ms: 3000, tokens: null, error_code: null },
      TRACE.spans[2],
    ] };
    stubFetch(traceHandler(nested));
    renderAdmin();
    openTab('Lượt chạy & hàng đợi');
    fireEvent.click(await screen.findByRole('button', { name: 'Xem các bước của lượt chạy run-traced' }));
    const dialog = await screen.findByRole('dialog');
    await within(dialog).findByText('A02 Tình trạng xe');
    expect(within(dialog).getAllByRole('treeitem')).toHaveLength(4);

    fireEvent.click(within(dialog).getByRole('button', { name: 'Thu nhánh delegation:abc' }));
    expect(within(dialog).queryByText('A02 Tình trạng xe')).not.toBeInTheDocument();
    expect(within(dialog).getAllByRole('treeitem')).toHaveLength(3);
    fireEvent.click(within(dialog).getByRole('button', { name: 'Mở hết' }));
    expect(within(dialog).getByText('A02 Tình trạng xe')).toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole('button', { name: 'Chỉ bước lỗi' }));
    const items = within(dialog).getAllByRole('treeitem').map((item) => item.textContent);
    expect(items).toHaveLength(2);  // bước lỗi và bước cha của nó
    expect(within(dialog).queryByText('A02 Tình trạng xe')).not.toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Chỉ bước lỗi' }));

    fireEvent.click(within(dialog).getByRole('button', { name: 'tool' }));
    expect(within(dialog).getAllByRole('treeitem').some((item) => item.textContent?.includes('tool:fleet_db.query'))).toBe(true);
    fireEvent.click(within(dialog).getByRole('button', { name: 'tool' }));

    expect(within(dialog).getByText(/Bấm một bước để xem chi tiết/)).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Xem chi tiết bước tool:fleet_db.query' }));
    const detail = within(dialog).getByRole('region', { name: 'Chi tiết bước' });
    expect(detail).toHaveTextContent('TimeoutError');
    expect(detail).toHaveTextContent('+2,0 s');
    expect(detail).toHaveTextContent('A01 Quản lý đội xe');
  });

  it('Tab Trace mở vào Tổng quan kiểu LangSmith Monitoring: Trace Count, Trace Latency P50/P99, tỷ lệ lỗi; đổi khoảng thời gian và nhóm theo agent', async () => {
    const stub = stubFetch(adminHandler);
    renderAdmin();
    openTab('Trace');
    expect(screen.queryByRole('heading', { name: 'Trace' })).not.toBeInTheDocument(); // tab đã là tiêu đề, không lặp
    expect(await screen.findByRole('region', { name: 'Số trace' })).toHaveTextContent('Thành công');
    expect(screen.getByRole('region', { name: 'Số trace' })).toHaveTextContent('Lỗi');
    expect(screen.getByRole('region', { name: 'Độ trễ trace' })).toHaveTextContent('P99');
    expect(screen.getByRole('region', { name: 'Tỷ lệ trace lỗi' })).toBeInTheDocument();
    expect(within(screen.getByRole('region', { name: 'Số trace' })).getByRole('img', { name: 'Số trace' })).toBeInTheDocument();
    expect(stub.callsTo('/api/v1/admin/run-metrics')[0].url).toContain('range=7d');

    fireEvent.click(screen.getByRole('button', { name: /^Khoảng\ thời\ gian(: |$)/ }));
    fireEvent.click(await screen.findByRole('option', { name: '24 giờ qua' }));
    await waitFor(() => expect(stub.callsTo('/api/v1/admin/run-metrics').some((call) => call.url.includes('range=24h'))).toBe(true));

    fireEvent.click(screen.getByRole('button', { name: /^Nhóm\ theo(: |$)/ }));
    fireEvent.click(await screen.findByRole('option', { name: 'Agent' }));
    await waitFor(() => expect(stub.callsTo('/api/v1/admin/run-metrics').some((call) => call.url.includes('group_by=agent'))).toBe(true));
    expect((await within(screen.getByRole('region', { name: 'Số trace' })).findAllByText('Điều phối mẫu')).length).toBeGreaterThan(0);
  });

  it('Tab Trace: nhóm Công cụ và Agent lấy từ DB của cAI', async () => {
    stubFetch(adminHandler);
    renderAdmin();
    openTab('Trace');
    fireEvent.click(await screen.findByRole('tab', { name: 'Công cụ' }));
    expect(await screen.findByRole('region', { name: 'Số lời gọi công cụ' })).toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'Tỷ lệ lời gọi công cụ lỗi' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('tab', { name: 'Agent' }));
    expect(await screen.findByRole('region', { name: 'Số trace' })).toBeInTheDocument();
  });

  it('Tab Trace: Lời gọi LLM và Chi phí & Token đọc từ LangSmith (tổng token, chi phí, nhóm theo model)', async () => {
    const stub = stubFetch(adminHandler);
    renderAdmin();
    openTab('Trace');
    fireEvent.click(await screen.findByRole('tab', { name: 'Lời gọi LLM' }));
    expect(await screen.findByRole('region', { name: 'Số lời gọi LLM' })).toHaveTextContent('Thành công');
    expect(screen.getByRole('region', { name: 'Độ trễ lời gọi LLM' })).toHaveTextContent('P99');
    expect(screen.getByRole('region', { name: 'Tỷ lệ lời gọi LLM lỗi' })).toBeInTheDocument();
    expect(stub.callsTo('/api/v1/admin/llm-metrics')[0].url).toContain('group_by=none');

    fireEvent.click(screen.getByRole('tab', { name: 'Chi phí & Token' }));
    expect(await screen.findByRole('region', { name: 'Token theo thời gian' })).toBeInTheDocument();
    // Không nhóm theo model: đọc từ trace gốc (route nhanh), không quét từng lời gọi model.
    expect(stub.callsTo('/api/v1/admin/cost-metrics').length).toBeGreaterThan(0);
    expect(screen.getByText('Tổng token').closest('div')).toHaveTextContent('8.400');  // 7 khoảng x (1000 + 200)
    expect(screen.getByText('Tổng chi phí').closest('div')).toHaveTextContent('$0,14');
    fireEvent.click(screen.getByRole('button', { name: /^Nhóm\ theo(: |$)/ }));
    fireEvent.click(await screen.findByRole('option', { name: 'Model' }));
    await waitFor(() => expect(stub.callsTo('/api/v1/admin/llm-metrics').some((call) => call.url.includes('group_by=model'))).toBe(true));
    expect((await within(screen.getByRole('region', { name: 'Token theo thời gian' })).findAllByText('gpt-a')).length).toBeGreaterThan(0);
  });

  it('Tab Trace: Điểm phản hồi đọc từ LangSmith; chưa có điểm thì nói rõ; LangSmith lỗi hiện tên lỗi kèm gợi ý', async () => {
    llmFeedbackEmpty = false;
    stubFetch(adminHandler);
    const { unmount } = render(<WithDirectory><AdminView devUser={ADMIN} /></WithDirectory>);
    openTab('Trace');
    fireEvent.click(await screen.findByRole('tab', { name: 'Điểm phản hồi' }));
    expect(await screen.findByRole('region', { name: 'Điểm phản hồi' })).toHaveTextContent('correctness');
    expect(screen.getByRole('region', { name: 'Số lượt chấm' })).toBeInTheDocument();
    unmount();

    llmFeedbackEmpty = true;
    stubFetch(adminHandler);
    render(<WithDirectory><AdminView devUser={ADMIN} /></WithDirectory>);
    openTab('Trace');
    fireEvent.click(await screen.findByRole('tab', { name: 'Điểm phản hồi' }));
    expect(await screen.findByText(/Chưa có điểm phản hồi nào trong LangSmith/)).toBeInTheDocument();
    llmFeedbackEmpty = false;
  });

  it('Tab Trace: LangSmith không đọc được thì báo tên lỗi kèm gợi ý và cho thử lại; tracing tắt thì nói tracing tắt', async () => {
    stubFetch((url, init) => (url.includes('/admin/llm-metrics')
      ? jsonResponse({ state: 'unavailable', error_type: 'LangSmithAuthError', truncated: false, window_start: T0, generated_at: T0, range: '7d', group_by: 'none', bucket_hours: 6, buckets: [], series: [] })
      : adminHandler(url, init)));
    renderAdmin();
    openTab('Trace');
    fireEvent.click(await screen.findByRole('tab', { name: 'Lời gọi LLM' }));
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('LangSmithAuthError');
    expect(alert).toHaveTextContent('LANGSMITH_API_KEY');
    expect(within(alert).getByRole('button', { name: 'Thử lại' })).toBeInTheDocument();
  });

  it('thanh tab Quản trị: ←/→/Home/End chuyển tab; chỉ tab đang chọn nằm trong thứ tự Tab (tabIndex)', async () => {
    stubFetch(adminHandler);
    renderAdmin();
    const tablist = await screen.findByRole('tablist', { name: 'Quản trị' });
    const tabs = within(tablist).getAllByRole('tab');
    expect(tabs.filter((tab) => tab.getAttribute('tabindex') === '0')).toHaveLength(1);
    tabs[0].focus();
    fireEvent.keyDown(tablist, { key: 'ArrowRight' });
    expect(tabs[1]).toHaveAttribute('aria-selected', 'true');
    expect(tabs[1]).toHaveFocus();
    fireEvent.keyDown(tablist, { key: 'End' });
    expect(tabs[tabs.length - 1]).toHaveAttribute('aria-selected', 'true');
    fireEvent.keyDown(tablist, { key: 'ArrowRight' });
    expect(tabs[0]).toHaveAttribute('aria-selected', 'true');
    fireEvent.keyDown(tablist, { key: 'ArrowLeft' });
    expect(tabs[tabs.length - 1]).toHaveFocus();
  });

  it('Tab Trace: danh sách chỉ run gốc, mở chi tiết kiểu Langfuse (cây/dòng thời gian, chọn bước), quay lại danh sách', async () => {
    const stub = stubFetch(traceHandler(TRACE));
    renderAdmin();
    // Tab mặc định giờ là Lượt chạy (đọc /admin/runs); danh sách trace không đọc thêm /admin/runs.
    const runsBefore = stub.callsTo('/api/v1/admin/runs').length;
    openTab('Trace');
    fireEvent.click(await screen.findByRole('button', { name: /Danh sách trace/ }));
    const list = await screen.findByRole('table', { name: 'Trace' });
    expect(stub.callsTo('/api/v1/admin/traces').length).toBeGreaterThan(0);
    expect(stub.callsTo('/api/v1/admin/runs').length).toBe(runsBefore);
    expect(within(list).getByText('1.500')).toBeInTheDocument();
    expect(within(list).getByRole('link', { name: 'Mở trace langsmith-only trên LangSmith' })).toHaveAttribute('href', 'https://smith.example/t/tr-3');
    expect(screen.getByText(/Đọc 3 trace từ LangSmith, 2 khớp/)).toBeInTheDocument();
    expect(within(list).getByText('$0,0123')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /^Trạng\ thái\ trace(: |$)/ }));
    fireEvent.click(await screen.findByRole('option', { name: 'Lỗi' }));
    expect(within(list).queryByRole('button', { name: 'Mở trace run-traced' })).not.toBeInTheDocument();
    expect(within(list).getByRole('button', { name: 'Mở trace run-bad' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /^Trạng\ thái\ trace(: |$)/ }));
    fireEvent.click(await screen.findByRole('option', { name: 'Tất cả' }));
    fireEvent.click(within(list).getByRole('button', { name: 'Mở trace run-traced' }));

    const steps = await screen.findByRole('region', { name: 'Các bước' });
    expect(await within(steps).findByText('A01 Quản lý đội xe')).toBeInTheDocument();
    expect(screen.getByText('Chọn một bước ở bên trái để xem chi tiết.')).toBeInTheDocument();
    expect(within(steps).getByRole('button', { name: 'Cây' })).toHaveAttribute('aria-pressed', 'true');

    fireEvent.click(within(steps).getByRole('button', { name: 'Dòng thời gian' }));
    expect(within(steps).getByRole('button', { name: 'Dòng thời gian' })).toHaveAttribute('aria-pressed', 'true');

    fireEvent.click(within(steps).getByRole('button', { name: 'Xem chi tiết bước tool:fleet_db.query' }));
    const preview = screen.getByRole('region', { name: 'Chi tiết' });
    expect(within(preview).getAllByText('tool:fleet_db.query').length).toBeGreaterThan(0);
    expect(within(preview).getByRole('region', { name: 'Chi tiết bước' })).toHaveTextContent('TimeoutError');
    expect(within(preview).getByText(/không hiển thị ở đây/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Danh sách trace/ }));
    expect(await screen.findByRole('table', { name: 'Trace' })).toBeInTheDocument();
  });

  it('Runs: run không có link trace → không có nút LangSmith, chỉ ghi chú', async () => {
    stubFetch(traceHandler({ ...TRACE, run_id: 'run-plain' }));
    renderAdmin();
    openTab('Lượt chạy & hàng đợi');
    fireEvent.click(await screen.findByRole('button', { name: 'Xem các bước của lượt chạy run-plain' }));
    const dialog = await screen.findByRole('dialog');
    await within(dialog).findByText('A01 Quản lý đội xe');
    expect(within(dialog).queryByRole('link', { name: 'Mở trong LangSmith' })).not.toBeInTheDocument();
    expect(within(dialog).getByText(/Chưa cấu hình link trace/)).toBeInTheDocument();
  });

  it('Ngăn trace: tracing tắt, chưa có trace, LangSmith lỗi (thử lại)', async () => {
    let body: unknown = { run_id: 'run-plain', trace_id: 't', state: 'tracing_off', total_ms: 0, total_tokens: 0, truncated: false, spans: [] };
    const stub = stubFetch((url, init) => (url.includes('/trace') ? jsonResponse(body) : adminHandler(url, init)));
    renderAdmin();
    openTab('Lượt chạy & hàng đợi');
    fireEvent.click(await screen.findByRole('button', { name: 'Xem các bước của lượt chạy run-plain' }));
    expect(await screen.findByText(/Tracing đang tắt nên chưa có trace/)).toBeInTheDocument();
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: /Đóng/ }));

    body = { run_id: 'run-plain', trace_id: 't', state: 'not_found', total_ms: 0, total_tokens: 0, truncated: false, spans: [] };
    fireEvent.click(await screen.findByRole('button', { name: 'Xem các bước của lượt chạy run-plain' }));
    expect(await screen.findByText(/chưa có trace/)).toBeInTheDocument();
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: /Đóng/ }));

    body = { run_id: 'run-plain', trace_id: 't', state: 'unavailable', error_type: 'LangSmithAuthError', total_ms: 0, total_tokens: 0, truncated: false, spans: [] };
    fireEvent.click(await screen.findByRole('button', { name: 'Xem các bước của lượt chạy run-plain' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Không đọc được trace từ LangSmith');
    expect(screen.getByRole('alert')).toHaveTextContent('LangSmithAuthError');
    expect(screen.getByRole('alert')).toHaveTextContent('LANGSMITH_API_KEY');
    body = TRACE;
    fireEvent.click(screen.getByRole('button', { name: 'Thử lại' }));
    expect(await screen.findByText('A01 Quản lý đội xe')).toBeInTheDocument();
    expect(stub.callsTo('/api/v1/admin/runs/run-plain/trace').length).toBeGreaterThanOrEqual(4);
  });

  it('Runs: chưa cấu hình link trace thì không hiện dòng ghi chú về cột Trace', async () => {
    stubFetch((url, init) => (url.includes('/admin/overview') ? jsonResponse({ ...OVERVIEW, trace_links_enabled: false }) : adminHandler(url, init)));
    renderAdmin();
    openTab('Lượt chạy & hàng đợi');
    expect(await screen.findByText('run-plain')).toBeInTheDocument();
    expect(screen.queryByText(/Cột Trace chỉ có link/)).not.toBeInTheDocument();
  });

  it('Phê duyệt: loại, trạng thái (kể cả hết hạn), người quyết định', async () => {
    stubFetch(adminHandler);
    renderAdmin();
    openTab('Phê duyệt');
    const table = await screen.findByRole('table', { name: 'Phê duyệt' });
    const approved = within(table).getByText('run-1:proposal').closest('tr')!;
    expect(approved).toHaveTextContent('Việc có tác động');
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
    expect(within(tools).getByText('ticket_lookup').closest('tr')).toHaveTextContent('20.000 · 1 MB · 20 s');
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
    fireEvent.click(screen.getByRole('button', { name: /^Kết\ quả(: |$)/ }));
    fireEvent.click(await screen.findByRole('option', { name: 'Từ chối' }));
    await waitFor(() => expect(stub.callsTo('/api/v1/admin/audit').some((call) => call.url.includes('decision=deny'))).toBe(true));
  });

  it('Audit: xuất CSV/JSONL theo đúng bộ lọc đang áp dụng; chạm trần thì cảnh báo (Spec 113 §5)', async () => {
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:audit'), revokeObjectURL: vi.fn() }));
    const stub = stubFetch((url, init) => {
      if (url.includes('/api/v1/admin/audit/export')) {
        const jsonl = url.includes('format=jsonl');
        return new Response(jsonl ? '{}\n' : '\ufeffcreated_at\n', { status: 200, headers: {
          'content-type': jsonl ? 'application/x-ndjson' : 'text/csv',
          'content-disposition': `attachment; filename="cai-audit-org-sample.${jsonl ? 'jsonl' : 'csv'}"`,
          'x-cai-truncated': jsonl ? 'true' : 'false' } });
      }
      return adminHandler(url, init);
    });
    renderAdmin();
    openTab('Audit');
    await screen.findByRole('table', { name: 'Audit' });
    fireEvent.change(screen.getByLabelText('Action'), { target: { value: 'org.export' } });
    fireEvent.click(screen.getByRole('button', { name: 'Tìm' }));
    fireEvent.click(screen.getByRole('button', { name: 'Xuất' }));
    const dialog = await screen.findByRole('dialog', { name: 'Xuất nhật ký audit' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Tải về' }));
    expect(await screen.findByText('Đã tải cai-audit-org-sample.csv.')).toBeInTheDocument();
    const [csv] = stub.callsTo('/api/v1/admin/audit/export');
    expect(csv.url).toContain('format=csv');
    expect(csv.url).toContain('action=org.export');
    expect(csv.url).toContain('scope=significant');
    expect(screen.queryByRole('dialog', { name: 'Xuất nhật ký audit' })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Xuất' }));
    const again = await screen.findByRole('dialog', { name: 'Xuất nhật ký audit' });
    fireEvent.click(within(again).getByRole('button', { name: 'JSONL' }));
    expect(within(again).getByText(/SIEM/)).toBeInTheDocument();
    fireEvent.click(within(again).getByRole('button', { name: 'Tải về' }));
    expect(await screen.findByText(/chỉ gồm 100 000 sự kiện mới nhất/)).toBeInTheDocument();
    expect(stub.callsTo('/api/v1/admin/audit/export')[1].url).toContain('format=jsonl');
    vi.unstubAllGlobals();
  });

  it('Audit: mặc định chỉ sự kiện quan trọng (scope=significant) kèm ghi chú; chọn Tất cả thì scope=all và ghi chú biến mất', async () => {
    const stub = stubFetch(adminHandler);
    renderAdmin();
    openTab('Audit');
    await screen.findByRole('table', { name: 'Audit' });
    expect(stub.callsTo('/api/v1/admin/audit')[0].url).toContain('scope=significant');
    fireEvent.click(screen.getByRole('button', { name: /^Hiển\ thị(: |$)/ }));
    fireEvent.click(await screen.findByRole('option', { name: /Tất cả, gồm lượt xem/ }));
    await waitFor(() => expect(stub.callsTo('/api/v1/admin/audit').some((call) => call.url.includes('scope=all'))).toBe(true));
    expect(screen.queryByText(/Đang ẩn các lượt xem thường lệ/)).not.toBeInTheDocument();
  });

  it('Quản trị chỉ còn tab vận hành (Tổng quan, Template ở thanh bên); số phê duyệt chờ nằm trên tab Phê duyệt', async () => {
    stubFetch(adminHandler);
    renderAdmin();
    const tabs = within(await screen.findByRole('tablist')).getAllByRole('tab').map((tab) => tab.textContent);
    expect(tabs.slice(0, 3)).toEqual(['Lượt chạy & hàng đợi', 'Trace', expect.stringMatching(/^Phê duyệt/)]);
    expect(tabs).not.toContain('Tổng quan');
    expect(tabs).not.toContain('Template');
    expect(await screen.findByRole('tab', { name: /Phê duyệt/ })).toHaveTextContent('4');
  });

  it('PermissionGroups: gom theo action; action nhiều tài nguyên thu gọn thành dòng đếm, bấm mở ra', () => {
    render(<PermissionGroups permissions={[
      { action: 'agent.execute', resource: 'agent:a' }, { action: 'agent.execute', resource: 'agent:b' },
      { action: 'agent.execute', resource: 'agent:c' }, { action: 'agent.execute', resource: 'agent:d' },
      { action: 'role.manage', resource: 'org:o' }]} />);
    const groups = screen.getAllByRole('listitem');
    expect(groups).toHaveLength(2);
    const collapsed = groups[0].querySelector('details')!;
    expect(collapsed).not.toHaveAttribute('open');
    expect(within(groups[0]).getByText('4 tài nguyên')).toBeInTheDocument();
    expect(groups[1].querySelector('details')).toBeNull();
    expect(groups[1]).toHaveTextContent('role.manage');
    expect(groups[1]).toHaveTextContent('org:o');
  });

  it('PermissionGroups: không có quyền thì hiện —', () => {
    render(<PermissionGroups permissions={[]} />);
    expect(screen.getByText('—')).toBeInTheDocument();
  });

  it('Role & quyền: mặc định là ma trận Policy theo actor — cột từ API, mức đã lưu của role, hàng agent chỉ đọc', async () => {
    stubFetch(adminHandler);
    renderAdmin();
    openTab('Role & quyền');
    const matrix = await screen.findByRole('table', { name: 'Policy theo actor' });
    // Tên cột theo accessible name (logo aria-hidden, vd. số "31" của logo Calendar không được đọc).
    expect(within(matrix).getAllByRole('columnheader')).toHaveLength(3);
    ['Actor', 'Google Calendar', 'servicedesk'].forEach((name, index) =>
      expect(within(matrix).getAllByRole('columnheader')[index]).toBe(within(matrix).getByRole('columnheader', { name })));
    // Ô hàng Người sửa được (có role.manage): nhãn ô nêu actor, connector và trạng thái hiện tại.
    expect(within(matrix).getByRole('button', { name: 'Chuyên viên rà soát: Google Calendar — Đọc' })).toBeInTheDocument();
    expect(within(matrix).getByRole('button', { name: 'Quản trị org: servicedesk — Không giới hạn' })).toBeInTheDocument();
    // Agent không dùng tool nào → "Không dùng"; agent không có trong danh bạ hiện bằng id; ô agent không sửa được.
    const orchestrator = within(matrix).getByRole('rowheader', { name: /Điều phối mẫu/ }).closest('tr')!;
    expect(orchestrator).toHaveTextContent('Điều phối mẫu: Google Calendar — Không dùng');
    const researcher = within(matrix).getByRole('rowheader', { name: /kb-researcher/ }).closest('tr')!;
    expect(researcher).toHaveTextContent('kb-researcher: Google Calendar — Đọc · ghi');
    expect(within(researcher).queryByRole('button', { name: /: .+ — / })).not.toBeInTheDocument();
    // Hàng agent xếp theo tên hiển thị; "Sửa trong Template" không lặp ở từng dòng — tên agent là link, gợi ý ở dòng nhóm.
    const agentRows = within(matrix).getAllByRole('rowheader').map((cell) => cell.textContent ?? '');
    const names = agentRows.filter((text) => /Điều phối mẫu|kb-researcher/.test(text));
    expect(names).toEqual([...names].sort((x, y) => x.localeCompare(y, ['vi', 'en'], { numeric: true, sensitivity: 'base' })));
    expect(within(matrix).queryAllByText('Sửa trong Template')).toHaveLength(0);
    expect(matrix).toHaveTextContent('Bấm tên agent để sửa quyền của agent trong Template');
    fireEvent.click(within(researcher).getByRole('button', { name: 'Sửa kb-researcher trong Template' }));
    expect(openTemplate).toHaveBeenCalledWith('kb-researcher');
  });

  it('Role & quyền: nhóm Agent nằm trên nhóm Người, mỗi nhóm đóng mở được', async () => {
    stubFetch(adminHandler);
    renderAdmin();
    openTab('Role & quyền');
    const matrix = await screen.findByRole('table', { name: 'Policy theo actor' });
    const agentsToggle = within(matrix).getByRole('button', { name: 'Agent' });
    const peopleToggle = within(matrix).getByRole('button', { name: 'Người' });
    expect(agentsToggle.compareDocumentPosition(peopleToggle) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    fireEvent.click(agentsToggle);
    expect(agentsToggle).toHaveAttribute('aria-expanded', 'false');
    expect(within(matrix).queryByRole('rowheader', { name: /kb-researcher/ })).not.toBeInTheDocument();
    expect(within(matrix).getByRole('button', { name: 'Quản trị org: servicedesk — Không giới hạn' })).toBeInTheDocument();
    fireEvent.click(peopleToggle);
    expect(within(matrix).queryByRole('button', { name: /Quản trị org: / })).not.toBeInTheDocument();
    fireEvent.click(agentsToggle);
    expect(within(matrix).getByRole('rowheader', { name: /kb-researcher/ })).toBeInTheDocument();
  });

  it('Role & quyền: sửa ô hàng Người thành nháp, Lưu gửi đúng các ô đã đổi kèm expected_template_version', async () => {
    const stub = stubFetch(adminHandler);
    renderAdmin();
    openTab('Role & quyền');
    const matrix = await screen.findByRole('table', { name: 'Policy theo actor' });
    expect(screen.queryByRole('button', { name: 'Lưu' })).not.toBeInTheDocument();
    pickCell(matrix, 'Chuyên viên rà soát: Google Calendar — Đọc', 'unset');
    pickCell(matrix, 'Quản trị org: servicedesk — Không giới hạn', 'blocked');
    expect(screen.getByRole('status')).toHaveTextContent('2 thay đổi chưa lưu');
    // Đặt lại đúng mức đã lưu thì ô rời khỏi nháp.
    pickCell(matrix, 'Quản trị org: servicedesk — Chặn', 'unset');
    expect(screen.getByRole('status')).toHaveTextContent('1 thay đổi chưa lưu');
    fireEvent.click(screen.getByRole('button', { name: 'Lưu' }));
    await waitFor(() => expect(stub.callsTo('/api/v1/admin/role-connector-policy').some((call) => call.method === 'PUT')).toBe(true));
    const put = stub.callsTo('/api/v1/admin/role-connector-policy').find((call) => call.method === 'PUT')!;
    expect(put.body).toEqual({ roles: { reviewer: { 'google:calendar': null } }, expected_template_version: 2 });
    expect(await screen.findByText('Đã lưu. Template version mới: v3.')).toBeInTheDocument();
  });

  it('Role & quyền: Lưu bị 409 thì tự đọc lại ma trận và giữ các ô đã sửa', async () => {
    const stub = stubFetch((url, init) => url.includes('/api/v1/admin/role-connector-policy') && init?.method === 'PUT'
      ? errorResponse(409, 'conflict', 'Template đã có version mới.') : adminHandler(url, init));
    renderAdmin();
    openTab('Role & quyền');
    const matrix = await screen.findByRole('table', { name: 'Policy theo actor' });
    pickCell(matrix, 'Quản trị org: servicedesk — Không giới hạn', 'read');
    const reads = () => stub.callsTo('/api/v1/admin/role-connector-policy').filter((call) => call.method === 'GET').length;
    const before = reads();
    fireEvent.click(screen.getByRole('button', { name: 'Lưu' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Đã tải lại và giữ các ô bạn sửa');
    await waitFor(() => expect(reads()).toBeGreaterThan(before));
    expect(within(matrix).getByRole('button', { name: 'Quản trị org: servicedesk — Đọc' })).toBeInTheDocument();
  });

  it('Role & quyền: Ma trận và Danh sách tách riêng — Tạo role chỉ ở Danh sách, nút Ma trận đếm ô chưa lưu', async () => {
    stubFetch(adminHandler);
    renderAdmin();
    openTab('Role & quyền');
    const matrix = await screen.findByRole('table', { name: 'Policy theo actor' });
    expect(screen.queryByRole('button', { name: '+ Tạo role' })).not.toBeInTheDocument();
    pickCell(matrix, 'Quản trị org: servicedesk — Không giới hạn', 'read');
    fireEvent.click(screen.getByRole('button', { name: 'Danh sách' }));
    expect(await screen.findByRole('button', { name: '+ Tạo role' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Ma trận/ })).toHaveTextContent('1');
    // Quay lại Ma trận: ô đã sửa vẫn còn.
    fireEvent.click(screen.getByRole('button', { name: /Ma trận/ }));
    expect(await screen.findByRole('button', { name: 'Quản trị org: servicedesk — Đọc' })).toBeInTheDocument();
  });

  it('Role & quyền: tab Template lưu version mới thì Role & quyền đọc lại (tránh 409 ở lần lưu sau)', async () => {
    const stub = stubFetch(adminHandler);
    renderAdmin();
    openTab('Role & quyền');
    await screen.findByRole('table', { name: 'Policy theo actor' });
    const reads = () => stub.callsTo('/api/v1/admin/role-connector-policy').filter((call) => call.method === 'GET').length;
    const before = reads();
    act(() => announceTemplateVersion(9, 'template-editor'));
    await waitFor(() => expect(reads()).toBeGreaterThan(before));
  });

  it('Role & quyền: cột connector mà danh mục mô tả là PostgreSQL hiện logo và tên "PostgreSQL"', async () => {
    stubFetch((url, init) => {
      if (url.includes('/api/v1/admin/role-connector-policy')) {
        return jsonResponse({ ...POLICY, columns: [...POLICY.columns,
          { key: 'directory:fleet-db', label: 'fleet-db', kind: 'other', product: null, tool_ids: ['fleet_export_kpi'] }] });
      }
      if (/\/api\/v1\/connectors$/.test(url)) {
        return jsonResponse({ template_version: 2, items: [
          { connector_id: 'fleet-db', name: 'DB mock', description: 'Đọc DB bằng role PostgreSQL riêng.', tools: [] },
          { connector_id: 'servicedesk', name: 'Bàn dịch vụ', description: 'Fixture ticket.', tools: [] }] });
      }
      return adminHandler(url, init);
    });
    renderAdmin();
    openTab('Role & quyền');
    const matrix = await screen.findByRole('table', { name: 'Policy theo actor' });
    expect(await within(matrix).findByRole('columnheader', { name: 'PostgreSQL' })).toBeInTheDocument();
    expect(within(matrix).getByRole('columnheader', { name: 'servicedesk' })).toBeInTheDocument();
    expect(within(matrix).getByRole('button', { name: 'Quản trị org: PostgreSQL — Không giới hạn' })).toBeInTheDocument();
  });

  it('Role & quyền: không có role.manage thì ma trận chỉ đọc', async () => {
    stubFetch((url, init) => url.includes('/api/v1/admin/role-connector-policy')
      ? jsonResponse({ ...POLICY, can_manage: false }) : adminHandler(url, init));
    renderAdmin();
    openTab('Role & quyền');
    const matrix = await screen.findByRole('table', { name: 'Policy theo actor' });
    expect(within(matrix).queryByRole('button', { name: /: .+ — / })).not.toBeInTheDocument();
    expect(within(matrix).getByRole('rowheader', { name: /Chuyên viên rà soát/ }).closest('tr'))
      .toHaveTextContent('Chuyên viên rà soát: Google Calendar — Đọc');
  });

  it('Role & quyền: chuyển sang Danh sách vẫn có Tạo/Sửa/Xóa khi có role.manage', async () => {
    stubFetch(adminHandler);
    renderAdmin();
    await openRoleList();
    const table = await screen.findByRole('table', { name: 'Role & quyền của org' });
    expect(screen.queryByRole('table', { name: 'Policy theo actor' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: '+ Tạo role' })).toBeInTheDocument();
    expect(within(table).getAllByRole('button', { name: 'Sửa' })).toHaveLength(2);
    expect(within(table).getAllByRole('button', { name: 'Xóa' })).toHaveLength(2);
  });

  it('Role & quyền: danh sách role, chip quyền theo action → resource, ghi chú có quyền quản trị', async () => {
    stubFetch(adminHandler);
    renderAdmin();
    await openRoleList();
    const table = await screen.findByRole('table', { name: 'Role & quyền của org' });
    expect(within(table).getByText('org-admin')).toBeInTheDocument();
    expect(within(table).getByText('reviewer')).toBeInTheDocument();
    // Quyền gom theo action: action một dòng, tài nguyên là chip bên cạnh.
    expect(within(table).getByText('role.manage').closest('li')).toHaveTextContent('org:org-sample');
    expect(within(table).getByText('source.read').closest('li')).toHaveTextContent('tool:metrics_query');
    expect(within(table).getByText('ops-manager')).toBeInTheDocument(); // reports_to của reviewer
    expect(screen.getByRole('button', { name: '+ Tạo role' })).toBeInTheDocument();
  });

  it('Role & quyền: tạo role mới — POST kèm expected_template_version, hiện version mới', async () => {
    const stub = stubFetch(adminHandler);
    renderAdmin();
    await openRoleList();
    fireEvent.click(await screen.findByRole('button', { name: '+ Tạo role' }));
    fireEvent.change(screen.getByLabelText('Role ID'), { target: { value: 'role-moi' } });
    fireEvent.change(screen.getByLabelText('Chức danh'), { target: { value: 'Role mới' } });
    fireEvent.click(screen.getByRole('button', { name: '+ Thêm quyền' }));
    fireEvent.change(screen.getByLabelText('Resource 1'), { target: { value: 'agent:sample-orchestrator' } });
    await waitFor(() => expect(screen.getByRole('button', { name: 'Lưu' })).toBeEnabled());
    fireEvent.click(screen.getByRole('button', { name: 'Lưu' }));
    await waitFor(() => expect(stub.callsTo('/api/v1/admin/roles').some((call) => call.method === 'POST')).toBe(true));
    const posted = stub.callsTo('/api/v1/admin/roles').find((call) => call.method === 'POST')!;
    expect(posted.body).toMatchObject({ role_id: 'role-moi', title: 'Role mới', expected_template_version: 2,
      permissions: [{ action: 'agent.read', resource: 'agent:sample-orchestrator' }] });
    await waitFor(() => expect(screen.getByRole('region', { name: 'Thông báo trạng thái' })).toHaveTextContent('Đã lưu. Template version mới: v3.'));
  });

  it('Role & quyền: sửa role — PUT theo role_id và replace permissions', async () => {
    const stub = stubFetch(adminHandler);
    renderAdmin();
    await openRoleList();
    const table = await screen.findByRole('table', { name: 'Role & quyền của org' });
    fireEvent.click(within(within(table).getByText('reviewer').closest('tr')!).getByRole('button', { name: 'Sửa' }));
    fireEvent.change(await screen.findByLabelText('Chức danh'), { target: { value: 'Chuyên viên rà soát (sửa)' } });
    fireEvent.click(screen.getByRole('button', { name: 'Lưu' }));
    await waitFor(() => expect(stub.callsTo('/api/v1/admin/roles/reviewer').some((call) => call.method === 'PUT')).toBe(true));
    const put = stub.callsTo('/api/v1/admin/roles/reviewer').find((call) => call.method === 'PUT')!;
    expect(put.body).toMatchObject({ title: 'Chuyên viên rà soát (sửa)', expected_template_version: 2,
      permissions: [{ action: 'source.read', resource: 'tool:metrics_query' }] });
  });

  it('Role & quyền: xóa role qua hộp thoại xác nhận — DELETE kèm expected_template_version', async () => {
    const stub = stubFetch(adminHandler);
    renderAdmin();
    await openRoleList();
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
    await openRoleList();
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
      currentPage: 'workspace' as const, onSelectPage: vi.fn(), currentPersona: DEV_PERSONAS[ADMIN],
      onLogout: vi.fn(), pendingTaskCount: 0, agents: [], conversations: [], conversationsLoading: false,
      conversationsError: null, onReloadConversations: vi.fn(), onNewConversation: vi.fn(), onSelectConversation: vi.fn(),
      isMobileOpen: false, onCloseMobile: vi.fn(), onToggleSidebar: vi.fn(),
    };
    const { rerender } = render(<MemoryRouter><Sidebar {...props} /></MemoryRouter>);
    expect(screen.queryByRole('button', { name: 'Quản trị' })).not.toBeInTheDocument();
    rerender(<MemoryRouter><Sidebar {...props} showAdmin /></MemoryRouter>);
    fireEvent.click(screen.getByRole('button', { name: 'Quản trị' }));
    expect(props.onSelectPage).toHaveBeenCalledWith('admin');
  });
});

describe('AdminView — trạng thái đang tải', () => {
  it('Tổng quan chưa có hình dạng cố định: vùng aria-busy với dòng chữ role="status", tải xong thì thay bằng nội dung', async () => {
    stubFetch(adminHandler);
    renderOverview();
    const busy = document.querySelector('[aria-busy="true"]')!;
    expect(within(busy as HTMLElement).getByRole('status')).toHaveTextContent('Đang tải');
    await screen.findByRole('region', { name: 'Lượt chạy' });
    expect(document.querySelector('[aria-busy="true"]')).toBeNull();
  });

  it('bảng Lượt chạy: skeleton giữ đúng số cột (7) trong vùng aria-busy, tải xong thì thay bằng bảng thật', async () => {
    stubFetch(adminHandler);
    renderAdmin();
    openTab('Lượt chạy & hàng đợi');
    const section = screen.getByRole('region', { name: 'Lượt chạy' });
    const busy = section.querySelector('[aria-busy="true"]')!;
    expect(busy).not.toBeNull();
    expect(within(section).queryByRole('status')).toBeNull();
    // Hàng tiêu đề + 5 hàng, mỗi hàng 7 ô.
    expect(busy.querySelectorAll('.skeleton')).toHaveLength(7 * 6);
    expect(await within(section).findByRole('table', { name: 'Lượt chạy' })).toBeInTheDocument();
    expect(section.querySelector('[aria-busy="true"]')).toBeNull();
    expect(section.querySelector('.skeleton')).toBeNull();
  });
});
