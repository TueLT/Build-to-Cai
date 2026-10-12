import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { errorResponse, jsonResponse, stubFetch } from '../../../test/apiStub';
import { changeLanguage } from '../../../i18n';
import { TemplateEditorView } from './TemplateEditorView';
import { modelFrom, patchOf, changeList, validate, stableEqual, type ApiContent } from './docs';
import { ROLE_ACTIONS } from '../roleActions';

/** Dữ liệu tổng hợp theo contract `/api/v1/admin/template-config` (Spec 061); không phải dữ liệu thật. */
const ADMIN = 'user-sample-admin';

const agent = (id: string, overrides: Record<string, unknown> = {}) => ({
  member_id: id, display_name: `Agent ${id}`, position: 'Specialist', responsibilities: '', supervisor_role: 'ops-manager',
  reports_to: null, model_ref: 'model-specialist', delegates: [], tools: [], corpora: [], effects: [], skills: [],
  instructions: `Hướng dẫn của ${id}`, disabled: false, ...overrides,
});

function content(): ApiContent {
  return {
    name: 'Template mẫu', description: 'Mô tả', shared_instructions: '# Quy ước\n',
    agents: [agent('stock-analyst', { tools: ['metrics_query'] }), agent('policy-reader')],
    skills: [{ skill_id: 'stock-review', name: 'Rà soát tồn kho', description: 'Dùng khi rà soát', required_tools: [], instructions: 'Các bước…' }],
    corpora: [{ corpus_id: 'stock-policy', description: 'Quy định tồn kho', source: { connector: 'fixture_file', params: { path: 'stock-policy.md', recursive: true } },
      strategy: 'full_context', max_tokens: 20000, readers: ['ops-manager'], requires_approval: false }],
    tools: [
      { tool_id: 'metrics_query', description: 'Đọc số liệu', connector: 'fixture_file', params: { path: 'stock-metrics.json' } },
      { tool_id: 'ticket_lookup', description: 'Tra ticket', connector: 'mcp', params: { server_ref: 'directory:servicedesk', remote_tool: 'lookup' } },
    ],
    effects: [{ effect_type: 'flag_risk', requires_approval: true, description: 'Báo rủi ro', recipient_role: 'ops-manager',
      payload_schema: { type: 'object', properties: { title: { type: 'string' }, summary: { type: 'string' } }, required: ['title', 'summary'] } }],
    roles: [
      { role_id: 'ops-manager', title: 'Trưởng vận hành', responsibilities: '', reports_to: null, permissions: [{ action: 'agent.read', resource: 'agent:stock-analyst' }] },
      { role_id: 'org-admin', title: 'Quản trị org', responsibilities: '', reports_to: null, permissions: [{ action: 'role.manage', resource: 'org:org-sample' }] },
    ],
    rooms: [], triggers: [{ trigger_id: 'daily', kind: 'routine', schedule: '07:30', timezone: 'Asia/Ho_Chi_Minh', target: 'stock-analyst', task_content: 'Rà soát' }],
    rules: { investigate_gate: false, interactions: [], evidence: [], approval_rules: [] },
    people: {
      people: [
        { principal_id: ADMIN, display_name: 'Quản trị org mẫu', org_id: 'org-sample', role_ids: ['org-admin'], reports_to: null, availability: 'available', position: 'Quản trị', responsibilities: '' },
        { principal_id: 'user-sample-manager', display_name: 'Trưởng vận hành kho', org_id: 'org-sample', role_ids: ['ops-manager'], reports_to: null, availability: 'available', position: 'Trưởng vận hành', responsibilities: '' },
      ],
      supervisors: [{ org_id: 'org-sample', agent: 'stock-analyst', principal_id: 'user-sample-manager' }],
    },
  };
}

function view(version: number, data: ApiContent) {
  return {
    org_id: 'org-sample', template_id: '_sample', template_version: version, digest: `d${version}`, content: data,
    options: { model_refs: ['model-specialist', 'model-coordinator'], builtin_tools: ['plan_update', 'metrics_query', 'knowledge_search'],
      roles: data.roles.map((r) => ({ role_id: r.role_id, title: r.title })) },
  };
}

/** Server giả: GET trả bản hiện tại, PUT áp các mục gửi lên và tăng version. */
const CREATION_OPTIONS = {
  template_version: 2, default_model_ref: 'model-specialist', model_catalog: ['model-specialist'], model_labels: {},
  supervisor_roles: ['ops-manager'], corpus_options: [], delegate_options: [], effect_options: [], parent_options: [],
  skill_options: [], tool_options: [], shared_instructions: '',
};

/** Số liệu 24 giờ theo agent (Spec 062); dữ liệu tổng hợp. */
const STATS = {
  window_start: '2026-10-07T08:00:00Z', generated_at: '2026-10-08T08:00:00Z',
  agents: [
    { agent_id: 'stock-analyst', runs: 10, succeeded: 8, failed: 1, waiting_approvals: 2, p50_duration_ms: 3100, hourly: Array(24).fill(0).map((_, i) => (i % 3 === 0 ? 1 : 0)) },
    { agent_id: 'policy-reader', runs: 4, succeeded: 4, failed: 0, waiting_approvals: 1, p50_duration_ms: 900, hourly: Array(24).fill(0) },
  ],
};

function server(options: { putError?: Response; data?: ApiContent; statsDenied?: boolean } = {}) {
  const v1 = { ...content(), description: 'Mô tả của v1' };
  const state = { version: 2, data: options.data ?? content(), history: { 1: v1 } as Record<number, ApiContent> };
  const stub = stubFetch((url, init) => {
    if (url.includes('/api/v1/admin/agent-stats')) {
      return options.statsDenied ? errorResponse(403, 'forbidden', 'Không đủ quyền (viewer_denied).') : jsonResponse(STATS);
    }
    if (url.includes('/api/v1/agents/creation-options')) return jsonResponse(CREATION_OPTIONS);
    if (url.includes('/api/v1/agents/') && url.endsWith('/status')) {
      return jsonResponse({ agent_id: 'policy-reader', template_version: state.version + 1, disabled: true, revision: 1 });
    }
    if (url.includes('/api/v1/admin/template-versions')) {
      return jsonResponse({ items: [
        { version: 2, template_id: '_sample', digest: 'd2', created_by: ADMIN, created_at: '2026-10-05T08:00:00Z', current: true, note: 'Đổi mô tả cho rõ' },
        { version: 1, template_id: '_sample', digest: 'd1', created_by: 'template-cli', created_at: '2026-10-01T08:00:00Z', current: false, note: null },
      ], next_cursor: null });
    }
    if (!url.includes('/api/v1/admin/template-config')) return undefined;
    const requested = Number(new URL(url, 'http://test').searchParams.get('version') || 0);
    if (requested && init?.method !== 'PUT') {
      const old = state.history[requested];
      return old ? jsonResponse(view(requested, old)) : errorResponse(404, 'not_found', 'Không tìm thấy version.');
    }
    if (init?.method === 'PUT') {
      if (options.putError) return options.putError;
      const { expected_template_version: _e, note: _n, ...sections } = JSON.parse(String(init.body)) as Record<string, unknown>;
      state.data = { ...state.data, ...sections } as ApiContent;
      state.version += 1;
      return jsonResponse({ template_version: state.version, digest: `d${state.version}`, changed_sections: Object.keys(sections) });
    }
    return jsonResponse(view(state.version, state.data));
  });
  return { stub, state };
}

const nav = () => screen.getByRole('navigation', { name: 'Các mục cấu hình' });
const goto = async (name: RegExp | string) => fireEvent.click(await within(await screen.findByRole('navigation', { name: 'Các mục cấu hình' })).findByRole('button', { name }));
const editor = (title: string) => screen.getByRole('region', { name: title });
const saveButton = () => screen.getByRole('button', { name: /^Lưu thành v/ });

describe('TemplateEditorView', () => {
  it('dải số liệu đầu màn và số liệu 24 giờ của agent đang xem (cột phải có thẻ Tác động)', async () => {
    server();
    render(<TemplateEditorView devUser={ADMIN} />);
    const strip = await screen.findByRole('region', { name: 'Tổng quan Template' });
    expect(within(strip).getByText('v2')).toBeInTheDocument();
    expect(await within(strip).findByText('Chạy 24h')).toBeInTheDocument();
    expect(within(strip).getByText('14')).toBeInTheDocument();
    expect(within(strip).getByText('Chờ duyệt').closest('.tp-kpi')).toHaveTextContent('3');
    expect(within(strip).getByText('Lỗi 24h').closest('.tp-kpi')).toHaveTextContent('1');
    fireEvent.click(within(nav()).getByRole('button', { name: 'Agent stock-analyst' }));
    const row = await screen.findByLabelText('Số liệu 24 giờ của agent này');
    expect(row).toHaveTextContent('10');
    expect(row).toHaveTextContent('88,9%');
    const right = screen.getByRole('complementary', { name: 'Thay đổi chưa lưu' });
    expect(within(right).getByText('Tác động của stock-analyst')).toBeInTheDocument();
    expect(within(right).getByRole('img', { name: 'Số lượt chạy theo giờ trong 24 giờ qua' })).toBeInTheDocument();
  });

  it('không có quyền xem số liệu (403) thì ẩn số liệu hoạt động, vẫn sửa được Template', async () => {
    server({ statsDenied: true });
    render(<TemplateEditorView devUser={ADMIN} />);
    const strip = await screen.findByRole('region', { name: 'Tổng quan Template' });
    expect(within(strip).getByText('v2')).toBeInTheDocument();
    await waitFor(() => expect(within(strip).queryByText('Chạy 24h')).not.toBeInTheDocument());
    fireEvent.click(within(nav()).getByRole('button', { name: 'Agent stock-analyst' }));
    expect(screen.queryByLabelText('Số liệu 24 giờ của agent này')).not.toBeInTheDocument();
    expect(screen.queryByText('Tác động của stock-analyst')).not.toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Biểu mẫu' })).toBeInTheDocument();
  });

  it('nút Ẩn/Hiện danh sách mục đóng mở cột bên trái và nhớ lựa chọn', async () => {
    window.localStorage.removeItem('cai.template.navOpen');
    server();
    render(<TemplateEditorView devUser={ADMIN} />);
    await screen.findByText('v2 đang áp dụng');
    const toggle = screen.getByRole('button', { name: /Ẩn danh sách mục/ });
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(nav()).toBeInTheDocument();
    fireEvent.click(toggle);
    expect(screen.queryByRole('navigation', { name: 'Các mục cấu hình' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Hiện danh sách mục/ })).toHaveAttribute('aria-expanded', 'false');
    expect(window.localStorage.getItem('cai.template.navOpen')).toBe('0');
    // Form vẫn dùng được khi cột đóng.
    expect(screen.getByRole('region', { name: 'Thông tin Template' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Hiện danh sách mục/ }));
    expect(nav()).toBeInTheDocument();
    expect(window.localStorage.getItem('cai.template.navOpen')).toBe('1');
  });

  it('bố cục 3 cột như mock: cột trái theo nhóm, giữa là biểu mẫu, phải là thay đổi chưa lưu', async () => {
    server();
    render(<TemplateEditorView devUser={ADMIN} />);
    expect(await screen.findByText('v2 đang áp dụng')).toBeInTheDocument();
    expect(screen.queryByText(/so với v2/)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /v2 đang áp dụng/ })).toBeInTheDocument();
    const left = nav();
    for (const group of ['Template', 'Người dùng', 'Agent', 'Tri thức và công cụ', 'Hành động và quyền', 'Phòng, quy tắc, lịch', 'Kỹ năng']) {
      expect(within(left).getByText(group)).toBeInTheDocument();
    }
    for (const item of ['Thông tin Template', 'Quy ước chung (AGENTS.md)', 'Người dùng và người giám sát', 'Agent stock-analyst', 'Kho tri thức', 'Công cụ', 'Hành động cần duyệt', 'Vai trò và quyền', 'Phòng chat', 'Quy tắc hội thoại', 'Lịch chạy tự động', 'Rà soát tồn kho']) {
      expect(within(left).getByRole('button', { name: item })).toBeInTheDocument();
    }
    expect(within(left).getByRole('button', { name: 'Thông tin Template' })).toHaveAttribute('aria-current', 'true');
    const right = screen.getByRole('complementary', { name: 'Thay đổi chưa lưu' });
    expect(within(right).getByText('Chưa có thay đổi. Sửa một trường ở giữa màn hình để bắt đầu.')).toBeInTheDocument();
    expect(within(right).getByLabelText('Ghi chú thay đổi (bắt buộc)')).toBeInTheDocument();
    expect(within(right).getByText('Chưa có thay đổi để lưu.')).toBeInTheDocument();
    expect(saveButton()).toBeDisabled();
    expect(screen.getByRole('tab', { name: 'Biểu mẫu' })).toHaveAttribute('aria-selected', 'true');
  });

  it('sửa một trường: hiện thay đổi trước/sau ở cột phải, cần ghi chú mới lưu được, lưu gửi đúng mục đã đổi kèm ghi chú', async () => {
    const { stub } = server();
    render(<TemplateEditorView devUser={ADMIN} />);
    await goto('Agent stock-analyst');
    fireEvent.change(within(editor('Agent stock-analyst')).getByLabelText('Hướng dẫn (instructions)'), { target: { value: 'Hướng dẫn mới' } });
    const right = screen.getByRole('complementary', { name: 'Thay đổi chưa lưu' });
    expect(within(right).getByText('Agent stock-analyst')).toBeInTheDocument();
    expect(within(right).getByText('Hướng dẫn')).toBeInTheDocument();
    expect(within(right).getByText('Hướng dẫn mới')).toBeInTheDocument();
    expect(screen.getByText('1 thay đổi chưa lưu', { selector: '.tp-status' })).toBeInTheDocument();
    expect(saveButton()).toBeDisabled();
    expect(within(right).getByText('Nhập ghi chú thay đổi để lưu.')).toBeInTheDocument();
    fireEvent.change(within(right).getByLabelText('Ghi chú thay đổi (bắt buộc)'), { target: { value: 'Làm rõ hướng dẫn' } });
    expect(saveButton()).toBeEnabled();
    fireEvent.click(saveButton());
    await waitFor(() => expect(screen.getByText('v3 đang áp dụng')).toBeInTheDocument());
    const put = stub.calls.find((call) => call.method === 'PUT')!;
    expect(Object.keys(put.body as object).sort()).toEqual(['agents', 'expected_template_version', 'note']);
    expect((put.body as { expected_template_version: number; note: string })).toMatchObject({ expected_template_version: 2, note: 'Làm rõ hướng dẫn' });
    expect(put.headers['Idempotency-Key']).toBeTruthy();
    expect(screen.getByText(/Làm rõ hướng dẫn/, { selector: 'li' })).toBeInTheDocument();
    expect(screen.getByText('Đã lưu thành v3.')).toBeInTheDocument();
    expect(screen.getByText('Đã lưu trong phiên này')).toBeInTheDocument();
  });

  it('dropdown tích chọn: tích nhiều mục liên tiếp (không đóng sau mỗi lần tích), chip hiện đủ', async () => {
    server();
    render(<TemplateEditorView devUser={ADMIN} />);
    await goto('Agent policy-reader');
    const form = within(editor('Agent policy-reader'));
    fireEvent.click(form.getByRole('button', { name: 'Chọn Công cụ (tools)' }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'metrics_query' }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'ticket_lookup' }));
    expect(screen.getByRole('checkbox', { name: 'metrics_query' })).toBeChecked();
    expect(screen.getByRole('checkbox', { name: 'ticket_lookup' })).toBeChecked();
    const chips = form.getByRole('list', { name: 'Công cụ (tools) đã chọn' });
    expect(within(chips).getByText('metrics_query')).toBeInTheDocument();
    expect(within(chips).getByText('ticket_lookup')).toBeInTheDocument();
    fireEvent.click(within(chips).getByRole('button', { name: 'Bỏ metrics_query' }));
    expect(within(chips).queryByText('metrics_query')).not.toBeInTheDocument();
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('checkbox', { name: 'ticket_lookup' })).not.toBeInTheDocument();
  });

  it('chú thích hiện qua ⓘ (hover/focus), không phải đoạn chữ hiện sẵn dưới ô', async () => {
    server();
    render(<TemplateEditorView devUser={ADMIN} />);
    await goto('Agent stock-analyst');
    const hint = within(editor('Agent stock-analyst')).getByRole('button', { name: 'Giải thích: Vai trò giám sát' });
    const card = document.getElementById(hint.getAttribute('aria-describedby')!)!;
    expect(card).toHaveAttribute('role', 'tooltip');
    expect(card).toHaveTextContent('Người giám sát agent này phải giữ đúng vai trò này.');
    expect(hint.closest('.hint-wrap')).not.toHaveClass('open');
    fireEvent.click(hint);
    expect(hint.closest('.hint-wrap')).toHaveClass('open');
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(hint.closest('.hint-wrap')).not.toHaveClass('open');
  });

  it('thêm mục mới (kho tri thức): mã sửa được, mục có nhãn Đã đổi; lỗi nằm ở cột phải và chặn lưu', async () => {
    const { stub } = server();
    render(<TemplateEditorView devUser={ADMIN} />);
    await goto('Kho tri thức');
    fireEvent.click(await screen.findByRole('button', { name: 'Thêm corpus' }));
    const form = within(editor('Kho tri thức'));
    const id = form.getAllByLabelText('Mã corpus').find((el) => (el as HTMLInputElement).value === 'corpus-moi-1') as HTMLInputElement;
    expect(id).not.toHaveAttribute('readonly');
    const right = screen.getByRole('complementary', { name: 'Thay đổi chưa lưu' });
    expect(within(right).getByText('Cần sửa trước khi lưu (1)')).toBeInTheDocument();
    expect(within(right).getByText('Cần mô tả.')).toBeInTheDocument();
    fireEvent.change(within(right).getByLabelText('Ghi chú thay đổi (bắt buộc)'), { target: { value: 'Thêm kho mới' } });
    expect(saveButton()).toBeDisabled();
    expect(within(right).getByText('Còn 1 lỗi cần sửa trước khi lưu.')).toBeInTheDocument();
    const description = form.getAllByLabelText('Mô tả').find((el) => (el as HTMLTextAreaElement).value === '') as HTMLTextAreaElement;
    fireEvent.change(description, { target: { value: 'Kho mới' } });
    expect(saveButton()).toBeEnabled();
    fireEvent.click(saveButton());
    await waitFor(() => expect(screen.getByText('v3 đang áp dụng')).toBeInTheDocument());
    const sent = (stub.calls.find((call) => call.method === 'PUT')!.body as { corpora: { corpus_id: string }[] }).corpora;
    expect(sent.map((c) => c.corpus_id)).toEqual(['stock-policy', 'corpus-moi-1']);
  });

  it('Vai trò và Người dùng sửa cùng một lần lưu; người giám sát chọn theo từng agent', async () => {
    const { stub } = server();
    render(<TemplateEditorView devUser={ADMIN} />);
    await goto('Vai trò và quyền');
    fireEvent.click(await screen.findByRole('button', { name: 'Thêm vai trò' }));
    await goto('Người dùng và người giám sát');
    fireEvent.click(await screen.findByRole('button', { name: 'Thêm người dùng' }));
    const people = within(editor('Người dùng và người giám sát'));
    const supervisor = people.getByLabelText('Agent stock-analyst') as HTMLSelectElement;
    expect(supervisor.value).toBe('user-sample-manager');
    fireEvent.change(supervisor, { target: { value: '' } });
    const right = screen.getByRole('complementary', { name: 'Thay đổi chưa lưu' });
    fireEvent.change(within(right).getByLabelText('Ghi chú thay đổi (bắt buộc)'), { target: { value: 'Thêm vai trò và người' } });
    fireEvent.click(saveButton());
    await waitFor(() => expect(screen.getByText('v3 đang áp dụng')).toBeInTheDocument());
    const body = stub.calls.find((call) => call.method === 'PUT')!.body as { roles: { role_id: string }[]; people: { people: { principal_id: string }[]; supervisors: unknown[] } };
    expect(body.roles.map((r) => r.role_id)).toEqual(['ops-manager', 'org-admin', 'vai-tro-moi-1']);
    expect(body.people.people.map((p) => p.principal_id)).toContain('user-moi-1');
    expect(body.people.supervisors).toEqual([]);
  });

  it('tab YAML hiện nội dung file nháp và cho chép', async () => {
    server();
    render(<TemplateEditorView devUser={ADMIN} />);
    await goto('Agent stock-analyst');
    fireEvent.click(screen.getByRole('tab', { name: 'YAML (nâng cao)' }));
    const pre = screen.getByLabelText('Nội dung file');
    expect(pre.textContent).toContain('member_id: stock-analyst');
    expect(pre.textContent).toContain('model_ref: model-specialist');
    expect(screen.getByText('templates/_sample/agents/stock-analyst.yaml')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Chép nội dung/ })).toBeInTheDocument();
    await goto('Rà soát tồn kho');
    fireEvent.click(screen.getByRole('tab', { name: 'YAML (nâng cao)' }));
    expect(screen.getByLabelText('Nội dung file').textContent).toMatch(/^---\nskill_id: stock-review/);
  });

  it('Hủy thay đổi qua bước xác nhận trả về bản trên server', async () => {
    server();
    render(<TemplateEditorView devUser={ADMIN} />);
    fireEvent.change(await within(await screen.findByRole('region', { name: 'Thông tin Template' })).findByLabelText('Tên hiển thị'), { target: { value: 'Tên mới' } });
    expect(screen.getAllByText('Tên mới').length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole('button', { name: 'Hủy thay đổi' }));
    expect(screen.getByText('Hủy 1 thay đổi chưa lưu? Không hoàn tác được.')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Hủy thay đổi' }));
    expect(within(editor('Thông tin Template')).getByLabelText('Tên hiển thị')).toHaveValue('Template mẫu');
    expect(screen.queryByText(/so với v2/)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /v2 đang áp dụng/ })).toBeInTheDocument();
  });

  it('server báo version đã đổi (409): hiện lý do và cho tải bản mới nhất', async () => {
    server({ putError: errorResponse(409, 'conflict', 'Template đã có version mới. Tải lại trước khi lưu để tránh ghi đè.') });
    render(<TemplateEditorView devUser={ADMIN} />);
    fireEvent.change(await within(await screen.findByRole('region', { name: 'Thông tin Template' })).findByLabelText('Mô tả'), { target: { value: 'Mô tả khác' } });
    fireEvent.change(screen.getByLabelText('Ghi chú thay đổi (bắt buộc)'), { target: { value: 'Đổi mô tả' } });
    fireEvent.click(saveButton());
    expect(await screen.findByRole('alert')).toHaveTextContent('Template đã có version mới');
    fireEvent.click(screen.getByRole('button', { name: 'Tải bản mới nhất (bỏ thay đổi của tôi)' }));
    await waitFor(() => expect(screen.getByRole('button', { name: /v2 đang áp dụng/ })).toBeInTheDocument());
  });

  it('người không có role.manage (403) thấy thông báo thiếu quyền, không có biểu mẫu', async () => {
    stubFetch(() => errorResponse(403, 'forbidden', 'Không đủ quyền (viewer_denied).'));
    render(<TemplateEditorView devUser="user-sample-manager" />);
    expect(await screen.findByText('Bạn không có quyền sửa cấu hình Template')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Lưu thành v/ })).not.toBeInTheDocument();
  });
});

/** Spec 062 (sửa đổi 10/10/2026): Template khai built-in `plan_update` + skill lập kế hoạch (`required_tools: [plan_update]`). */
function planningContent(): ApiContent {
  const c = content();
  return {
    ...c,
    tools: [...c.tools, { tool_id: 'plan_update', description: 'Kế hoạch và thẻ bước' }],
    skills: [...c.skills, { skill_id: 'planning-work', name: 'Lập kế hoạch', description: 'Khi yêu cầu cần nhiều bước',
      required_tools: ['plan_update'], instructions: 'Gọi tool plan_update trước lần giao việc đầu.' }],
  };
}

describe('TemplateEditorView — lập kế hoạch là tool `plan_update` + skill (Spec 062 sửa đổi 10/10)', () => {
  it('admin bind tool plan_update trong "Công cụ (tools)" của agent và gắn skill lập kế hoạch; thiếu tool thì báo lỗi, chặn lưu', async () => {
    const { stub } = server({ data: planningContent() });
    render(<TemplateEditorView devUser={ADMIN} />);
    await goto('Agent policy-reader');
    const form = within(editor('Agent policy-reader'));
    // Không còn khối "Chế độ kế hoạch" (planning: mode/min_steps).
    expect(form.queryByText('Chế độ kế hoạch')).not.toBeInTheDocument();
    expect(form.queryByLabelText('Số bước tối thiểu cần kế hoạch')).not.toBeInTheDocument();
    fireEvent.click(form.getByRole('button', { name: 'Chọn Kỹ năng (skills)' }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'planning-work' }));
    fireEvent.keyDown(document, { key: 'Escape' });
    const right = screen.getByRole('complementary', { name: 'Thay đổi chưa lưu' });
    expect(within(right).getByText('Kỹ năng “planning-work” cần công cụ plan_update nhưng agent chưa chọn.')).toBeInTheDocument();
    fireEvent.change(within(right).getByLabelText('Ghi chú thay đổi (bắt buộc)'), { target: { value: 'Bật lập kế hoạch' } });
    expect(saveButton()).toBeDisabled();
    fireEvent.click(form.getByRole('button', { name: 'Chọn Công cụ (tools)' }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'plan_update' }));
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(within(form.getByRole('list', { name: 'Công cụ (tools) đã chọn' })).getByText('plan_update')).toBeInTheDocument();
    expect(saveButton()).toBeEnabled();
    fireEvent.click(saveButton());
    await waitFor(() => expect(screen.getByText('v3 đang áp dụng')).toBeInTheDocument());
    const sent = stub.calls.find((call) => call.method === 'PUT')!.body as { agents: { member_id: string; tools: string[]; skills: string[] }[] };
    const reader = sent.agents.find((a) => a.member_id === 'policy-reader')!;
    expect(reader.tools).toEqual(['plan_update']);
    expect(reader.skills).toEqual(['planning-work']);
    expect(Object.keys(reader)).not.toContain('planning');
  });

  it('admin sửa nội dung skill lập kế hoạch (tên, mô tả, thân, công cụ cần dùng); tool plan_update là built-in không khai nguồn', async () => {
    const { stub } = server({ data: planningContent() });
    render(<TemplateEditorView devUser={ADMIN} />);
    await goto('Lập kế hoạch');
    const form = within(editor('Lập kế hoạch'));
    expect(within(form.getByRole('list', { name: 'Công cụ cần dùng đã chọn' })).getByText('plan_update')).toBeInTheDocument();
    fireEvent.change(form.getByLabelText('Tên kỹ năng'), { target: { value: 'Lập kế hoạch và thẻ bước' } });
    fireEvent.change(form.getByLabelText('Mô tả (agent dùng để chọn kỹ năng)'), { target: { value: 'Khi cần từ hai việc trở lên' } });
    fireEvent.change(form.getByLabelText('Nội dung (markdown)'), { target: { value: 'Tên bước ≤ 50 ký tự, mở đầu bằng động từ.' } });
    await goto('Công cụ');
    const tools = within(editor('Công cụ'));
    expect(tools.getAllByText('Công cụ có sẵn của platform, không khai connector. Chỉ có mô tả để agent biết khi nào dùng.').length)
      .toBeGreaterThan(0);
    const right = screen.getByRole('complementary', { name: 'Thay đổi chưa lưu' });
    fireEvent.change(within(right).getByLabelText('Ghi chú thay đổi (bắt buộc)'), { target: { value: 'Sửa cách lập kế hoạch' } });
    fireEvent.click(saveButton());
    await waitFor(() => expect(screen.getByText('v3 đang áp dụng')).toBeInTheDocument());
    const sent = (stub.calls.find((call) => call.method === 'PUT')!.body as { skills: Record<string, unknown>[] }).skills;
    expect(sent.find((skill) => skill.skill_id === 'planning-work')).toEqual({
      skill_id: 'planning-work', name: 'Lập kế hoạch và thẻ bước', description: 'Khi cần từ hai việc trở lên',
      required_tools: ['plan_update'], instructions: 'Tên bước ≤ 50 ký tự, mở đầu bằng động từ.' });
  });
});

describe('docs', () => {
  const meta = { templateId: '_sample', orgId: 'org-sample', modelRefs: ['model-specialist'], builtinTools: ['metrics_query'] };

  it('modelFrom/patchOf: chỉ các mục đã đổi, kể cả khi sửa kỹ năng (front matter + thân)', () => {
    const c = content();
    const model = modelFrom(c, meta);
    const draft = structuredClone(model.docs);
    expect(Object.keys(patchOf(model, model.docs, draft))).toEqual([]);
    draft['skill:stock-review'].body = 'Thân mới';
    draft.template.description = 'Mô tả mới';
    draft.people.supervisors = [];
    expect(Object.keys(patchOf(model, model.docs, draft)).sort()).toEqual(['description', 'people', 'skills']);
    expect((patchOf(model, model.docs, draft).skills as { instructions: string }[])[0].instructions).toBe('Thân mới');
  });

  it('changeList nêu từng trường đổi kèm đường dẫn; validate bắt lỗi tham chiếu và mã sai', () => {
    const model = modelFrom(content(), meta);
    const draft = structuredClone(model.docs);
    draft['agent:stock-analyst'].tools = ['khong-co'];
    draft.corpora.corpora.push({ corpus_id: 'Sai Ma', description: '', source: { connector: 'x', params: {} }, strategy: 'full_context', max_tokens: 1, readers: [] });
    const changes = changeList(Object.keys(draft), model.docs, draft);
    expect(changes.find((c) => c.e === 'agent:stock-analyst')?.p).toBe('tools.0');
    const messages = validate(model, model.docs, draft, ['agent.read', 'role.manage']).list.map((i) => i.msg);
    expect(messages).toContain('Không có công cụ “khong-co”.');
    expect(messages).toContain('Mã chỉ gồm chữ thường, số và gạch ngang (không dấu cách).');
    expect(messages).toContain('Cần mô tả.');
  });

  it('validate nhận quyền ticket.* của Spec 065 trên org (Template có ticket không bị chặn lưu)', () => {
    const model = modelFrom(content(), meta);
    const draft = structuredClone(model.docs);
    draft.roles.roles[1].permissions.push({ action: 'ticket.create', resource: 'org:org-sample' }, { action: 'ticket.manage', resource: 'org:org-sample' });
    const messages = validate(model, model.docs, draft, Object.keys(ROLE_ACTIONS)).list.map((i) => i.msg);
    expect(messages).not.toContain('Hành động quyền không hợp lệ.');
  });

  it('stableEqual coi khóa thiếu như null và không phụ thuộc thứ tự khóa', () => {
    expect(stableEqual({ a: 1, b: { c: 2 } }, { b: { c: 2 }, a: 1 })).toBe(true);
    expect(stableEqual({ a: 1, x: null }, { a: 1 })).toBe(true);
    expect(stableEqual({ a: [1, 2] }, { a: [2, 1] })).toBe(false);
  });
});

describe('TemplateEditorView — tiếng Anh', () => {
  afterEach(async () => { await changeLanguage('vi'); });

  it('đổi ngôn ngữ app sang English thì nhãn, nút và thông báo của màn hiển thị tiếng Anh', async () => {
    server();
    await changeLanguage('en');
    render(<TemplateEditorView devUser={ADMIN} />);
    expect(await screen.findByText('v2 in use')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Template info' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Shared rules (AGENTS.md)' })).toBeInTheDocument();
    expect(screen.getByText('Unsaved changes')).toBeInTheDocument();
    expect(screen.getByText('Change note (required)')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Save as v3' })).toBeDisabled();
    expect(screen.queryByText(/from v2/)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /v2 in use/ })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Form' })).toBeInTheDocument();
    expect(screen.queryByText('Thông tin Template')).not.toBeInTheDocument();
  });

  it('lỗi kiểm tra và nhãn có biến hiển thị đúng tiếng Anh', async () => {
    server();
    await changeLanguage('en');
    render(<TemplateEditorView devUser={ADMIN} />);
    fireEvent.click(within(await screen.findByRole('navigation', { name: 'Configuration sections' })).getByRole('button', { name: 'Knowledge sources' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Add knowledge source' }));
    const right = screen.getByRole('complementary', { name: 'Unsaved changes' });
    expect(within(right).getByText('Fix before saving (1)')).toBeInTheDocument();
    expect(within(right).getByText('Description is required.')).toBeInTheDocument();
  });
});

describe('TemplateEditorView — lịch sử version', () => {
  it('bấm nhãn version mở dropdown: từng version có số, người lưu, ghi chú; version chưa có ghi chú hiện chữ rõ ràng', async () => {
    server();
    render(<TemplateEditorView devUser={ADMIN} />);
    fireEvent.click(await screen.findByRole('button', { name: /v2 đang áp dụng/ }));
    const list = await screen.findByRole('list', { name: 'Lịch sử version' });
    const rows = within(list).getAllByRole('listitem');
    expect(rows).toHaveLength(2);
    expect(within(rows[0]).getByText('v2')).toBeInTheDocument();
    expect(within(rows[0]).getByText('hiện tại')).toBeInTheDocument();
    expect(within(rows[0]).getByText('Đổi mô tả cho rõ')).toBeInTheDocument();
    expect(within(rows[1]).getByText('(không có ghi chú)')).toBeInTheDocument();
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('list', { name: 'Lịch sử version' })).not.toBeInTheDocument();
  });
});

describe('TemplateEditorView — nạp version cũ', () => {
  it('bấm một version cũ thì nội dung của nó vào bản nháp, cột phải liệt kê thay đổi, lưu tạo version mới', async () => {
    const { stub } = server();
    render(<TemplateEditorView devUser={ADMIN} />);
    fireEvent.click(await screen.findByRole('button', { name: /v2 đang áp dụng/ }));
    const row = await screen.findByRole('button', { name: 'Nạp nội dung v1' });
    fireEvent.click(row);
    await waitFor(() => expect(within(editor('Thông tin Template')).queryByLabelText('Mô tả')).toHaveValue('Mô tả của v1'));
    expect(document.querySelector('.tp-restore-note')).toHaveTextContent('Đang xem nội dung v1 trong bản nháp');
    const right = screen.getByRole('complementary', { name: 'Thay đổi chưa lưu' });
    expect(within(right).getByText('Mô tả của v1')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /^Lưu thành v/ }));
    await waitFor(() => expect(screen.getByRole('button', { name: /v3 đang áp dụng/ })).toBeInTheDocument());
    const put = stub.calls.find((call) => call.method === 'PUT')!.body as { description: string; note: string };
    expect(put.description).toBe('Mô tả của v1');
    expect(stub.calls.some((call) => call.url.includes('version=1'))).toBe(true);
  });

  it('bản hiện hành trong danh sách không bấm được', async () => {
    server();
    render(<TemplateEditorView devUser={ADMIN} />);
    fireEvent.click(await screen.findByRole('button', { name: /v2 đang áp dụng/ }));
    expect(await screen.findByRole('button', { name: 'Nạp nội dung v2' })).toBeDisabled();
  });
});

describe('TemplateEditorView — thêm và tắt agent', () => {
  it('tắt agent: xác nhận rồi gọi POST /agents/{id}/status với version đang xem', async () => {
    const { stub } = server();
    render(<TemplateEditorView devUser={ADMIN} />);
    await goto('Agent policy-reader');
    // Nút tắt nằm ở "Vùng nguy hiểm" cuối trang; bấm thì hiện hộp thoại bắt gõ đúng tên agent mới cho xác nhận.
    const zone = await screen.findByRole('region', { name: 'Vùng nguy hiểm' });
    fireEvent.click(within(zone).getByRole('button', { name: 'Tắt agent' }));
    const dialog = await screen.findByRole('dialog');
    const confirm = within(dialog).getByRole('button', { name: 'Tôi hiểu, tắt agent này' });
    expect(confirm).toBeDisabled();
    const name = within(dialog).getByText(/Agent policy-reader|policy-reader/, { selector: 'strong' }).textContent!;
    const input = within(dialog).getByLabelText('Tên agent để xác nhận');
    // Không cho dán/chép tên vào ô xác nhận: phải tự gõ.
    expect(fireEvent.paste(input, { clipboardData: { getData: () => name } })).toBe(false);
    expect(fireEvent.copy(within(dialog).getByText(name, { selector: 'strong' }))).toBe(false);
    expect(input).toHaveValue('');
    fireEvent.change(input, { target: { value: name.slice(0, -1) } });
    expect(confirm).toBeDisabled();
    fireEvent.change(input, { target: { value: name } });
    expect(confirm).toBeEnabled();
    fireEvent.click(confirm);
    await waitFor(() => expect(stub.calls.some((call) => call.url.endsWith('/api/v1/agents/policy-reader/status'))).toBe(true));
    const call = stub.calls.find((c) => c.url.endsWith('/status'))!;
    expect(call.method).toBe('POST');
    expect(call.body).toEqual({ expected_template_version: 2, disabled: true });
  });

  it('xóa agent là nút mẫu: bắt gõ đúng tên, rồi báo tính năng đang bị tắt và không gọi API nào', async () => {
    const { stub } = server();
    render(<TemplateEditorView devUser={ADMIN} />);
    await goto('Agent policy-reader');
    const zone = await screen.findByRole('region', { name: 'Vùng nguy hiểm' });
    const before = stub.calls.length;
    fireEvent.click(within(zone).getByRole('button', { name: 'Xóa agent' }));
    const dialog = await screen.findByRole('dialog');
    const confirm = within(dialog).getByRole('button', { name: 'Tôi hiểu, xóa agent này' });
    expect(confirm).toBeDisabled();
    const name = within(dialog).getByText(/policy-reader/, { selector: 'strong' }).textContent!;
    fireEvent.change(within(dialog).getByLabelText('Tên agent để xác nhận'), { target: { value: name } });
    fireEvent.click(confirm);
    expect(await screen.findByText('Tính năng xóa agent hiện đang bị hệ thống tắt.')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Đã hiểu' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(stub.calls.length).toBe(before);
  });

  it('thêm agent: mở form tạo từ tùy chọn của server; khi có thay đổi chưa lưu thì nút bị khóa', async () => {
    server();
    render(<TemplateEditorView devUser={ADMIN} />);
    fireEvent.click(await screen.findByRole('button', { name: /Thêm agent/ }));
    // Form mở ngay trong khung soạn (không phải hộp thoại) nên menu bên trái vẫn dùng được.
    expect(await screen.findByRole('region', { name: 'Thêm agent' })).toBeInTheDocument();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('thêm agent: tự lưu nháp, chuyển sang mục khác rồi quay lại vẫn còn và nút báo có bản nháp', async () => {
    window.localStorage.clear();
    server();
    render(<TemplateEditorView devUser={ADMIN} />);
    fireEvent.click(await screen.findByRole('button', { name: /Thêm agent/ }));
    const form = await screen.findByRole('region', { name: 'Thêm agent' });
    fireEvent.change(within(form).getByLabelText('ID agent'), { target: { value: 'kho-moi' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Lưu nháp' }));
    expect(within(form).getByText(/Đã lưu nháp lúc/)).toBeInTheDocument();
    await goto('Agent policy-reader');
    expect(screen.queryByRole('region', { name: 'Thêm agent' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Thêm agent · bản nháp/ }));
    const again = await screen.findByRole('region', { name: 'Thêm agent' });
    expect(within(again).getByLabelText('ID agent')).toHaveValue('kho-moi');
    fireEvent.click(within(again).getByRole('button', { name: 'Bỏ nháp' }));
    expect(within(again).getByLabelText('ID agent')).toHaveValue('');
    window.localStorage.clear();
  });

  it('agent đã tạo mặc định bị khóa; "Chỉnh sửa agent" mở khóa, chưa lưu thì không khóa lại được', async () => {
    server();
    render(<TemplateEditorView devUser={ADMIN} />);
    await goto('Agent policy-reader');
    const field = await within(editor('Agent policy-reader')).findByLabelText('Hướng dẫn (instructions)');
    expect(field).toBeDisabled();
    expect(screen.getByText('Đang khóa')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Chỉnh sửa agent' }));
    expect(within(editor('Agent policy-reader')).getByLabelText('Hướng dẫn (instructions)')).toBeEnabled();
    fireEvent.change(within(editor('Agent policy-reader')).getByLabelText('Hướng dẫn (instructions)'), { target: { value: 'Sửa hướng dẫn' } });
    expect(screen.getByRole('button', { name: 'Khóa lại' })).toBeDisabled();
  });

  it('có thay đổi chưa lưu thì không thêm/tắt agent được', async () => {
    server();
    render(<TemplateEditorView devUser={ADMIN} />);
    await goto('Agent policy-reader');
    fireEvent.change(await within(editor('Agent policy-reader')).findByLabelText('Hướng dẫn (instructions)'), { target: { value: 'Sửa hướng dẫn' } });
    expect(screen.getByRole('button', { name: /Thêm agent/ })).toBeDisabled();
    expect(within(screen.getByRole('region', { name: 'Vùng nguy hiểm' })).getByRole('button', { name: 'Tắt agent' })).toBeDisabled();
  });
});
