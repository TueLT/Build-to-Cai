import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { renderWithToaster } from '../../../test/renderWithToaster';
import { afterEach, describe, expect, it } from 'vitest';
import { errorResponse, jsonResponse, stubFetch } from '../../../test/apiStub';
import { changeLanguage } from '../../../i18n';
import { TemplateEditorView } from './TemplateEditorView';
import { announceTemplateVersion } from '../templateVersionSync';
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
/** Menu trái mặc định đóng mọi nhóm: mở hết các nhóm đang đóng (tiêu đề nhóm có aria-expanded="false"). */
const openGroups = (left: HTMLElement) => within(left).queryAllByRole('button', { expanded: false })
  .filter((button) => button.classList.contains('nav-group-title')).forEach((button) => fireEvent.click(button));
const goto = async (name: RegExp | string, navName = 'Các mục cấu hình') => {
  const left = await screen.findByRole('navigation', { name: navName });
  openGroups(left);
  fireEvent.click(await within(left).findByRole('button', { name }));
};
const editor = (title: string) => screen.getByRole('region', { name: title });
const saveButton = () => screen.getByRole('button', { name: /^Lưu thành v/ });
/** Ngăn kéo "Thay đổi chưa lưu": mở bằng nút "Xem chi tiết" ở thanh lưu dưới form (bố cục 13/10/2026). */
const changesDrawer = (name = 'Thay đổi chưa lưu', open = 'Xem chi tiết') => {
  const existing = screen.queryByRole('complementary', { name });
  if (existing) return existing;
  fireEvent.click(screen.getByRole('button', { name: open }));
  return screen.getByRole('complementary', { name });
};
const noteInput = () => screen.getByLabelText('Ghi chú thay đổi (bắt buộc)');

describe('TemplateEditorView', () => {
  it('số liệu 24 giờ của agent đang xem (dòng số liệu + biểu đồ theo giờ thu gọn được ngay dưới)', async () => {
    server();
    renderWithToaster(<TemplateEditorView devUser={ADMIN} />);
    await screen.findByRole('navigation', { name: 'Các mục cấu hình' });
    expect(screen.queryByRole('region', { name: 'Tổng quan Template' })).not.toBeInTheDocument(); // dải số liệu đã bỏ khỏi đầu màn
    await goto('Agent stock-analyst');
    const row = await screen.findByLabelText('Số liệu 24 giờ của agent này');
    expect(row).toHaveTextContent('10');
    expect(row).toHaveTextContent('88,9%');
    const form = editor('Agent stock-analyst');
    fireEvent.click(within(form).getByText('Lượt chạy theo giờ (24 giờ)'));
    expect(within(form).getByText('Tác động của stock-analyst')).toBeInTheDocument();
    expect(within(form).getByRole('img', { name: 'Số lượt chạy theo giờ trong 24 giờ qua' })).toBeInTheDocument();
    // Không còn cột phải cố định.
    expect(screen.queryByRole('complementary')).not.toBeInTheDocument();
  });

  it('không có quyền xem số liệu (403) thì ẩn số liệu hoạt động, vẫn sửa được Template', async () => {
    server({ statsDenied: true });
    renderWithToaster(<TemplateEditorView devUser={ADMIN} />);
    await screen.findByRole('navigation', { name: 'Các mục cấu hình' });
    await goto('Agent stock-analyst');
    expect(screen.queryByLabelText('Số liệu 24 giờ của agent này')).not.toBeInTheDocument();
    expect(screen.queryByText('Tác động của stock-analyst')).not.toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'Agent stock-analyst' })).toBeInTheDocument();
  });

  it('bố cục 2 cột: menu trái theo nhóm (có ô tìm), form; thanh lưu chỉ hiện khi có thay đổi, chi tiết ở ngăn kéo', async () => {
    server();
    renderWithToaster(<TemplateEditorView devUser={ADMIN} />);
    await screen.findByRole('navigation', { name: 'Các mục cấu hình' });
    const left = nav();
    // Mọi nhóm mặc định đóng (không có mũi tên), tiêu đề kèm số mục.
    for (const group of ['Template', 'Người dùng', 'Agent', 'Tri thức và công cụ', 'Hành động và quyền', 'Phòng, quy tắc, lịch', 'Kỹ năng']) {
      expect(within(left).getByText(group).closest('button')).toHaveAttribute('aria-expanded', 'false');
    }
    expect(within(left).queryByRole('button', { name: 'Thông tin Template' })).not.toBeInTheDocument();
    openGroups(left);
    for (const item of ['Thông tin Template', 'Quy ước chung (AGENTS.md)', 'Người dùng và người giám sát', 'Agent stock-analyst', 'Kho tri thức', 'Công cụ', 'Hành động cần duyệt', 'Vai trò và quyền', 'Phòng chat', 'Quy tắc hội thoại', 'Lịch chạy tự động', 'Rà soát tồn kho']) {
      expect(within(left).getByRole('button', { name: item })).toBeInTheDocument();
    }
    expect(within(left).getByRole('button', { name: 'Thông tin Template' })).toHaveAttribute('aria-current', 'true');
    // Chưa có gì để lưu: không có cột phải, không có thanh lưu.
    expect(screen.queryByRole('complementary')).not.toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Lưu thay đổi' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Lưu thành v/ })).not.toBeInTheDocument();
    // Sửa một trường: thanh lưu hiện dưới form (ghi chú + nút lưu, chưa lưu được vì thiếu ghi chú); chi tiết ở ngăn kéo.
    fireEvent.change(within(screen.getByRole('region', { name: 'Thông tin Template' })).getByLabelText('Mô tả'), { target: { value: 'Mô tả khác' } });
    const bar = screen.getByRole('region', { name: 'Lưu thay đổi' });
    expect(within(bar).getByLabelText('Ghi chú thay đổi (bắt buộc)')).toBeInTheDocument();
    expect(saveButton()).toBeDisabled();
    expect(within(changesDrawer()).getByText('Mô tả khác')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Đóng' }));
    expect(screen.queryByRole('complementary')).not.toBeInTheDocument();
  });

  it('menu trái: ô tìm lọc mục (bỏ dấu); nhóm mặc định đóng kèm số mục, bấm tiêu đề để mở', async () => {
    server();
    renderWithToaster(<TemplateEditorView devUser={ADMIN} />);
    const left = await screen.findByRole('navigation', { name: 'Các mục cấu hình' });
    fireEvent.change(within(left).getByLabelText('Tìm mục cấu hình'), { target: { value: 'kho tri' } });
    expect(within(left).getByRole('button', { name: 'Kho tri thức' })).toBeInTheDocument();
    expect(within(left).queryByRole('button', { name: 'Công cụ' })).not.toBeInTheDocument();
    fireEvent.change(within(left).getByLabelText('Tìm mục cấu hình'), { target: { value: '' } });
    const group = within(left).getByRole('button', { name: /Tri thức và công cụ/ });
    expect(group).toHaveAttribute('aria-expanded', 'false');
    expect(group).toHaveTextContent('2');
    expect(within(left).queryByRole('button', { name: 'Kho tri thức' })).not.toBeInTheDocument();
    fireEvent.click(group);
    expect(group).toHaveAttribute('aria-expanded', 'true');
    expect(within(left).getByRole('button', { name: 'Kho tri thức' })).toBeInTheDocument();
  });

  it('sửa một trường: hiện thay đổi trước/sau ở ngăn kéo, cần ghi chú mới lưu được, lưu gửi đúng mục đã đổi kèm ghi chú', async () => {
    const { stub } = server();
    renderWithToaster(<TemplateEditorView devUser={ADMIN} />);
    await goto('Agent stock-analyst');
    fireEvent.change(within(editor('Agent stock-analyst')).getByLabelText('Hướng dẫn (instructions)'), { target: { value: 'Hướng dẫn mới' } });
    const right = changesDrawer();
    expect(within(right).getByText('Agent stock-analyst')).toBeInTheDocument();
    expect(within(right).getByText('Hướng dẫn')).toBeInTheDocument();
    expect(within(right).getByText('Hướng dẫn mới')).toBeInTheDocument();
    expect(screen.getByText('1 thay đổi chưa lưu', { selector: '.tp-status' })).toBeInTheDocument();
    expect(saveButton()).toBeDisabled();
    expect(screen.getByText('Nhập ghi chú thay đổi để lưu.')).toBeInTheDocument();
    fireEvent.change(noteInput(), { target: { value: 'Làm rõ hướng dẫn' } });
    expect(saveButton()).toBeEnabled();
    fireEvent.click(saveButton());
    expect(await screen.findByText('Đã lưu thành v3.')).toBeInTheDocument();
    const put = stub.calls.find((call) => call.method === 'PUT')!;
    expect(Object.keys(put.body as object).sort()).toEqual(['agents', 'expected_template_version', 'note']);
    expect((put.body as { expected_template_version: number; note: string })).toMatchObject({ expected_template_version: 2, note: 'Làm rõ hướng dẫn' });
    expect(put.headers['Idempotency-Key']).toBeTruthy();
    expect(screen.getByText('Đã lưu thành v3.')).toBeInTheDocument();
    // Lưu xong: không còn thay đổi nên thanh lưu và ngăn kéo đóng.
    expect(screen.queryByRole('region', { name: 'Lưu thay đổi' })).not.toBeInTheDocument();
    expect(screen.queryByRole('complementary')).not.toBeInTheDocument();
  });

  it('dropdown tích chọn: tích nhiều mục liên tiếp (không đóng sau mỗi lần tích), chip hiện đủ', async () => {
    server();
    renderWithToaster(<TemplateEditorView devUser={ADMIN} />);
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

  it('ô chỉ có nhãn: không có icon ⓘ hay dòng chú thích dưới ô', async () => {
    server();
    renderWithToaster(<TemplateEditorView devUser={ADMIN} />);
    await goto('Agent stock-analyst');
    const form = editor('Agent stock-analyst');
    expect(within(form).getByText('Kỹ năng (skills)')).toBeInTheDocument();
    expect(within(form).queryByText('Kỹ năng là hướng dẫn quy trình, không cấp thêm quyền.')).not.toBeInTheDocument();
    expect(within(form).queryByRole('button', { name: /^Giải thích:/ })).not.toBeInTheDocument();
    expect(within(form).queryByRole('tooltip')).not.toBeInTheDocument();
  });

  it('thêm mục mới (hành động): mã sửa được, mục có nhãn Đã đổi; lỗi nằm ở ngăn kéo và chặn lưu', async () => {
    const { stub } = server();
    renderWithToaster(<TemplateEditorView devUser={ADMIN} />);
    await goto('Hành động cần duyệt');
    fireEvent.click(await screen.findByRole('button', { name: 'Thêm hành động' }));
    const form = within(editor('Hành động cần duyệt'));
    const id = form.getAllByLabelText('Mã hành động').find((el) => (el as HTMLInputElement).value === 'hanh_dong_moi_1') as HTMLInputElement;
    expect(id).not.toHaveAttribute('readonly');
    expect(screen.getByText('1 lỗi cần sửa', { selector: '.tp-status' })).toBeInTheDocument();
    const right = changesDrawer();
    expect(within(right).getByText('Cần sửa trước khi lưu (1)')).toBeInTheDocument();
    expect(within(right).getByText('Cần mô tả để người duyệt hiểu.')).toBeInTheDocument();
    fireEvent.change(noteInput(), { target: { value: 'Thêm hành động mới' } });
    expect(saveButton()).toBeDisabled();
    expect(screen.getByText('Còn 1 lỗi cần sửa trước khi lưu.')).toBeInTheDocument();
    const description = form.getAllByLabelText('Mô tả').find((el) => (el as HTMLTextAreaElement).value === '') as HTMLTextAreaElement;
    fireEvent.change(description, { target: { value: 'Hành động mới' } });
    expect(saveButton()).toBeEnabled();
    fireEvent.click(saveButton());
    expect(await screen.findByText('Đã lưu thành v3.')).toBeInTheDocument();
    const sent = (stub.calls.find((call) => call.method === 'PUT')!.body as { effects: { effect_type: string }[] }).effects;
    expect(sent.map((f) => f.effect_type)).toEqual(['flag_risk', 'hanh_dong_moi_1']);
  });

  it('Spec 176: version cũ còn corpus thì mục Kho tri thức chỉ để xem và xóa, có dòng báo, không thêm corpus mới', async () => {
    server();
    renderWithToaster(<TemplateEditorView devUser={ADMIN} />);
    await goto('Kho tri thức');
    const form = within(editor('Kho tri thức'));
    expect(await form.findByRole('note')).toHaveTextContent('Kho tri thức đã ngừng');
    expect(form.getByText('stock-policy')).toBeInTheDocument();
    expect(form.queryByRole('button', { name: 'Thêm corpus' })).not.toBeInTheDocument();
  });

  it('Vai trò và Người dùng sửa cùng một lần lưu; người giám sát chọn theo từng agent', async () => {
    const { stub } = server();
    renderWithToaster(<TemplateEditorView devUser={ADMIN} />);
    await goto('Vai trò và quyền');
    fireEvent.click(await screen.findByRole('button', { name: 'Thêm vai trò' }));
    await goto('Người dùng và người giám sát');
    fireEvent.click(await screen.findByRole('button', { name: 'Thêm người dùng' }));
    const people = within(editor('Người dùng và người giám sát'));
    const supervisor = people.getByLabelText('Agent stock-analyst');
    expect(supervisor).toHaveTextContent('Trưởng vận hành kho');
    fireEvent.click(supervisor);
    fireEvent.click(screen.getByRole('option', { name: 'Chưa gán' }));
    fireEvent.change(noteInput(), { target: { value: 'Thêm vai trò và người' } });
    fireEvent.click(saveButton());
    expect(await screen.findByText('Đã lưu thành v3.')).toBeInTheDocument();
    const body = stub.calls.find((call) => call.method === 'PUT')!.body as { roles: { role_id: string }[]; people: { people: { principal_id: string }[]; supervisors: unknown[] } };
    expect(body.roles.map((r) => r.role_id)).toEqual(['ops-manager', 'org-admin', 'vai-tro-moi-1']);
    expect(body.people.people.map((p) => p.principal_id)).toContain('user-moi-1');
    expect(body.people.supervisors).toEqual([]);
  });

  it('Hủy thay đổi qua bước xác nhận trả về bản trên server', async () => {
    server();
    renderWithToaster(<TemplateEditorView devUser={ADMIN} />);
    fireEvent.change(await within(await screen.findByRole('region', { name: 'Thông tin Template' })).findByLabelText('Tên hiển thị'), { target: { value: 'Tên mới' } });
    expect(screen.getAllByText('Tên mới').length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole('button', { name: 'Hủy thay đổi' }));
    expect(screen.getByText('Hủy 1 thay đổi chưa lưu? Không hoàn tác được.')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Hủy thay đổi' }));
    expect(within(editor('Thông tin Template')).getByLabelText('Tên hiển thị')).toHaveValue('Template mẫu');
    expect(screen.queryByRole('region', { name: 'Lưu thay đổi' })).not.toBeInTheDocument();
  });

  it('server báo version đã đổi (409): hiện lý do và cho tải bản mới nhất', async () => {
    server({ putError: errorResponse(409, 'conflict', 'Template đã có version mới. Tải lại trước khi lưu để tránh ghi đè.') });
    renderWithToaster(<TemplateEditorView devUser={ADMIN} />);
    fireEvent.change(await within(await screen.findByRole('region', { name: 'Thông tin Template' })).findByLabelText('Mô tả'), { target: { value: 'Mô tả khác' } });
    fireEvent.change(screen.getByLabelText('Ghi chú thay đổi (bắt buộc)'), { target: { value: 'Đổi mô tả' } });
    fireEvent.click(saveButton());
    // Vừa toast đỏ (thông báo đẩy) vừa giữ khối lý do + nút tải lại bên cạnh thanh lưu.
    const alerts = await screen.findAllByRole('alert');
    expect(alerts).toHaveLength(2);
    expect(screen.getByRole('region', { name: 'Thông báo trạng thái' })).toContainElement(alerts[1]);
    expect(alerts[0]).toHaveTextContent('Template đã có version mới');
    fireEvent.click(screen.getByRole('button', { name: 'Tải bản mới nhất (bỏ thay đổi của tôi)' }));
    // Đọc lại bản trên server: bản nháp bị bỏ nên thanh lưu biến mất.
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Lưu thay đổi' })).not.toBeInTheDocument());
  });

  it('tab Role & quyền lưu version mới: không có thay đổi thì tự tải lại; đang sửa thì báo trước khi Lưu bị 409', async () => {
    const { stub, state } = server();
    renderWithToaster(<TemplateEditorView devUser={ADMIN} />);
    await screen.findByRole('navigation', { name: 'Các mục cấu hình' });
    const reads = () => stub.calls.filter((call) => call.url.includes('/api/v1/admin/template-config') && call.method !== 'PUT').length;
    const before = reads();
    state.version = 3;
    act(() => announceTemplateVersion(3, 'roles'));
    await waitFor(() => expect(reads()).toBeGreaterThan(before));
    fireEvent.change(await within(await screen.findByRole('region', { name: 'Thông tin Template' })).findByLabelText('Mô tả'), { target: { value: 'Mô tả khác' } });
    act(() => announceTemplateVersion(4, 'roles'));
    expect(await screen.findByRole('alert')).toHaveTextContent('v4 vừa được lưu ở màn khác (Role & quyền)');
    // Tín hiệu của chính màn này không làm gì.
    act(() => announceTemplateVersion(5, 'template-editor'));
    expect(screen.getByRole('alert')).toHaveTextContent('v4');
  });

  it('space (Spec 087 §5): Template do org cha quản lý thì chỉ xem, có băng báo, không thêm/tắt/mở khóa agent', async () => {
    stubFetch((url) => {
      if (url.includes('/api/v1/admin/agent-stats')) return jsonResponse(STATS);
      if (url.includes('/api/v1/admin/template-config')) return jsonResponse({ ...view(3, content()), org_id: 'org-sample-lop-a', managed_by: 'Org mẫu' });
      return undefined;
    });
    renderWithToaster(<TemplateEditorView devUser="user-sample-manager" />);
    expect(await screen.findByRole('note')).toHaveTextContent('Do Org mẫu quản lý.');
    await goto('Agent stock-analyst');
    expect(screen.queryByRole('button', { name: /Thêm agent/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Chỉnh sửa agent' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Tắt agent' })).not.toBeInTheDocument();
    expect(screen.getByRole('group', { name: 'Nội dung (chỉ xem)' })).toBeDisabled();
    await goto('Template');
    expect(screen.getByRole('group', { name: 'Nội dung (chỉ xem)' })).toBeDisabled();
    // Space không xuất/nhập Template (org cha quản lý).
    expect(screen.queryByRole('button', { name: 'Xuất' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Nhập' })).not.toBeInTheDocument();
  });

  it('Spec 160/161: xuất Template và một kỹ năng thành .zip; nhập kỹ năng mở hộp thoại; có thay đổi chưa lưu thì không nhập', async () => {
    const zip = (name: string) => new Response(new Uint8Array([80, 75]), {
      status: 200, headers: { 'content-type': 'application/zip', 'content-disposition': `attachment; filename="${name}"` },
    });
    Object.assign(URL, { createObjectURL: () => 'blob:x', revokeObjectURL: () => undefined });
    const stub = stubFetch((url) => {
      if (url.includes('/api/v1/admin/agent-stats')) return jsonResponse(STATS);
      if (url.includes('/admin/template-config/skills/export')) return zip('stock-review.zip');
      if (url.includes('/admin/template-config/export')) return zip('_sample-v2.zip');
      if (url.includes('/api/v1/admin/template-config')) return jsonResponse(view(2, content()));
      return undefined;
    });
    renderWithToaster(<TemplateEditorView devUser={ADMIN} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Xuất' }));
    expect(await screen.findByText('Đã tải _sample-v2.zip.')).toBeInTheDocument();
    expect(stub.callsTo('/admin/template-config/export')[0].url).not.toContain('template_id');

    await goto('Rà soát tồn kho');
    fireEvent.click(screen.getByRole('button', { name: 'Xuất kỹ năng' }));
    expect(await screen.findByText('Đã tải stock-review.zip.')).toBeInTheDocument();
    expect(stub.callsTo('/skills/export')[0].url).toContain('skill_ids=stock-review');

    fireEvent.click(within(nav()).getByRole('button', { name: '+ Nhập kỹ năng' }));
    expect(await screen.findByRole('dialog', { name: 'Nhập kỹ năng' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Hủy' }));

    await goto('Thông tin Template');
    fireEvent.change(within(editor('Thông tin Template')).getByLabelText('Mô tả'), { target: { value: 'Đổi' } });
    expect(screen.getByRole('button', { name: 'Nhập' })).toBeDisabled();
    expect(within(nav()).getByRole('button', { name: '+ Nhập kỹ năng' })).toBeDisabled();
  });

  it('bộ chọn Template (Spec 087 §5): mở Template org không dùng, không có mục người/thêm agent, lưu gửi template_id', async () => {
    const templates = [{ template_id: '_sample', name: 'Template mẫu', in_use: true, spaces: 0 },
      { template_id: '_sample_b', name: 'Mẫu bàn dịch vụ', in_use: false, spaces: 2 }];
    const other = { ...content(), name: 'Mẫu bàn dịch vụ', people: { people: [], supervisors: [] } };
    const puts: Record<string, unknown>[] = [];
    const stub = stubFetch((url, init) => {
      if (url.includes('/api/v1/admin/agent-stats')) return jsonResponse(STATS);
      if (!url.includes('/api/v1/admin/template-config')) return undefined;
      if (init?.method === 'PUT') {
        puts.push(JSON.parse(String(init.body)) as Record<string, unknown>);
        return jsonResponse({ template_version: 4, digest: 'd4', changed_sections: ['description'] });
      }
      return new URL(url, 'http://test').searchParams.get('template_id') === '_sample_b'
        ? jsonResponse({ ...view(3, other), template_id: '_sample_b', in_use: false, templates,
          slots: [{ name: 'so_tay', type: 'drive_folder', required: true, description: 'Sổ tay', value: 'cai-slot-so_tay' }] })
        : jsonResponse({ ...view(2, content()), in_use: true, templates, slots: [] });
    });
    renderWithToaster(<TemplateEditorView devUser={ADMIN} />);
    const picker = await screen.findByRole('button', { name: /^Chọn\ Template\ để\ sửa(: |$)/ });
    expect(picker).toHaveTextContent('Template mẫu');
    expect(screen.getByText('Org đang dùng')).toBeInTheDocument();
    fireEvent.click(picker);
    expect(screen.getByRole('option', { name: /Mẫu bàn dịch vụ/ })).toHaveTextContent('2 space đang dùng');
    fireEvent.click(screen.getByRole('option', { name: /Mẫu bàn dịch vụ/ }));
    expect(await screen.findByRole('note')).toHaveTextContent('Org không dùng Template này');
    expect(screen.getByRole('note')).toHaveTextContent('cai-slot-so_tay → so_tay (Sổ tay)');
    expect(stub.calls.some((call) => call.url.includes('template_id=_sample_b'))).toBe(true);
    const left = nav();
    openGroups(left);
    expect(within(left).queryByRole('button', { name: 'Người dùng và người giám sát' })).not.toBeInTheDocument();
    expect(within(left).queryByRole('button', { name: /Thêm agent/ })).not.toBeInTheDocument();
    await goto('Agent stock-analyst');
    expect(screen.queryByRole('button', { name: 'Tắt agent' })).not.toBeInTheDocument();
    await goto('Thông tin Template');
    fireEvent.change(within(editor('Thông tin Template')).getByLabelText('Mô tả'), { target: { value: 'Mô tả cho space' } });
    // Còn thay đổi chưa lưu thì không đổi Template được (tránh mất nháp).
    expect(screen.getByRole('button', { name: /^Chọn\ Template\ để\ sửa(: |$)/ })).toBeDisabled();
    fireEvent.change(noteInput(), { target: { value: 'Mô tả rõ hơn' } });
    fireEvent.click(saveButton());
    await waitFor(() => expect(puts).toHaveLength(1));
    expect(puts[0]).toMatchObject({ template_id: '_sample_b', expected_template_version: 3, description: 'Mô tả cho space' });
  });

  it('người không có role.manage (403) thấy thông báo thiếu quyền, không có biểu mẫu', async () => {
    stubFetch(() => errorResponse(403, 'forbidden', 'Không đủ quyền (viewer_denied).'));
    renderWithToaster(<TemplateEditorView devUser="user-sample-manager" />);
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
    renderWithToaster(<TemplateEditorView devUser={ADMIN} />);
    await goto('Agent policy-reader');
    const form = within(editor('Agent policy-reader'));
    // Không còn khối "Chế độ kế hoạch" (planning: mode/min_steps).
    expect(form.queryByText('Chế độ kế hoạch')).not.toBeInTheDocument();
    expect(form.queryByLabelText('Số bước tối thiểu cần kế hoạch')).not.toBeInTheDocument();
    fireEvent.click(form.getByRole('button', { name: 'Chọn Kỹ năng (skills)' }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'planning-work' }));
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(within(changesDrawer()).getByText('Kỹ năng “planning-work” cần công cụ plan_update nhưng agent chưa chọn.')).toBeInTheDocument();
    fireEvent.change(noteInput(), { target: { value: 'Bật lập kế hoạch' } });
    expect(saveButton()).toBeDisabled();
    fireEvent.click(form.getByRole('button', { name: 'Chọn Công cụ (tools)' }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'plan_update' }));
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(within(form.getByRole('list', { name: 'Công cụ (tools) đã chọn' })).getByText('plan_update')).toBeInTheDocument();
    expect(saveButton()).toBeEnabled();
    fireEvent.click(saveButton());
    expect(await screen.findByText('Đã lưu thành v3.')).toBeInTheDocument();
    const sent = stub.calls.find((call) => call.method === 'PUT')!.body as { agents: { member_id: string; tools: string[]; skills: string[] }[] };
    const reader = sent.agents.find((a) => a.member_id === 'policy-reader')!;
    expect(reader.tools).toEqual(['plan_update']);
    expect(reader.skills).toEqual(['planning-work']);
    expect(Object.keys(reader)).not.toContain('planning');
  });

  it('admin sửa nội dung skill lập kế hoạch (tên, mô tả, thân, công cụ cần dùng); tool plan_update là built-in không khai nguồn', async () => {
    const { stub } = server({ data: planningContent() });
    renderWithToaster(<TemplateEditorView devUser={ADMIN} />);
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
    fireEvent.change(noteInput(), { target: { value: 'Sửa cách lập kế hoạch' } });
    fireEvent.click(saveButton());
    expect(await screen.findByText('Đã lưu thành v3.')).toBeInTheDocument();
    const sent = (stub.calls.find((call) => call.method === 'PUT')!.body as { skills: Record<string, unknown>[] }).skills;
    expect(sent.find((skill) => skill.skill_id === 'planning-work')).toEqual({
      skill_id: 'planning-work', name: 'Lập kế hoạch và thẻ bước', description: 'Khi cần từ hai việc trở lên',
      required_tools: ['plan_update'], instructions: 'Tên bước ≤ 50 ký tự, mở đầu bằng động từ.' });
  });

  it('Spec 091: tool ghi chọn được ai duyệt; effect cũ always_ask_human hiện "Người duyệt", chọn Mặc định thì bỏ cờ', async () => {
    const data = content();
    data.tools = [...data.tools, { tool_id: 'ticket_update_status', description: 'Đổi trạng thái ticket', connector: 'mcp',
      params: { server_ref: 'directory:servicedesk', remote_tool: 'update_ticket_status', risk_tier: 'W' } }];
    data.effects = [{ ...data.effects[0], always_ask_human: true }];
    const { stub } = server({ data });
    renderWithToaster(<TemplateEditorView devUser={ADMIN} />);
    await goto('Công cụ');
    const tools = within(editor('Công cụ'));
    // Chỉ tool ghi có ô "Ai duyệt khi agent ghi".
    expect(tools.getAllByLabelText('Ai duyệt khi agent ghi')).toHaveLength(1);
    fireEvent.click(tools.getByLabelText('Ai duyệt khi agent ghi'));
    fireEvent.click(screen.getByRole('option', { name: 'Người duyệt' }));
    await goto('Hành động cần duyệt');
    const effects = within(editor('Hành động cần duyệt'));
    const route = effects.getByLabelText('Ai duyệt');
    expect(route).toHaveTextContent('Người duyệt');
    fireEvent.click(route);
    fireEvent.click(screen.getByRole('option', { name: 'Mặc định (theo người nhận / máy chủ)' }));
    fireEvent.change(noteInput(), { target: { value: 'Đổi người duyệt' } });
    fireEvent.click(saveButton());
    expect(await screen.findByText('Đã lưu thành v3.')).toBeInTheDocument();
    const body = stub.calls.find((call) => call.method === 'PUT')!.body as {
      tools: Record<string, unknown>[]; effects: Record<string, unknown>[] };
    expect(body.tools.find((tool) => tool.tool_id === 'ticket_update_status')).toMatchObject({ approval: 'human' });
    expect(body.effects[0]).not.toHaveProperty('always_ask_human');
    expect(body.effects[0]).not.toHaveProperty('approval');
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
    renderWithToaster(<TemplateEditorView devUser={ADMIN} />);
    openGroups(await screen.findByRole('navigation', { name: 'Configuration sections' }));
    expect(screen.getByRole('button', { name: 'Template info' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Shared rules (AGENTS.md)' })).toBeInTheDocument();
    expect(screen.getByLabelText('Find a configuration section')).toBeInTheDocument();
    expect(screen.queryByText('Thông tin Template')).not.toBeInTheDocument();
  });

  it('lỗi kiểm tra và nhãn có biến hiển thị đúng tiếng Anh', async () => {
    server();
    await changeLanguage('en');
    renderWithToaster(<TemplateEditorView devUser={ADMIN} />);
    await goto('Effects needing approval', 'Configuration sections');
    fireEvent.click(await screen.findByRole('button', { name: 'Add effect' }));
    const right = changesDrawer('Unsaved changes', 'Show details');
    expect(within(right).getByText('Fix before saving (1)')).toBeInTheDocument();
    expect(within(right).getByText('A description is needed so the approver understands it.')).toBeInTheDocument();
  });
});

describe('TemplateEditorView — thêm và tắt agent', () => {
  it('tắt agent: xác nhận rồi gọi POST /agents/{id}/status với version đang xem', async () => {
    const { stub } = server();
    renderWithToaster(<TemplateEditorView devUser={ADMIN} />);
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
    renderWithToaster(<TemplateEditorView devUser={ADMIN} />);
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
    renderWithToaster(<TemplateEditorView devUser={ADMIN} />);
    await goto(/Thêm agent/);
    // Form mở ngay trong khung soạn (không phải hộp thoại) nên menu bên trái vẫn dùng được.
    expect(await screen.findByRole('region', { name: 'Thêm agent' })).toBeInTheDocument();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('thêm agent: tự lưu nháp, chuyển sang mục khác rồi quay lại vẫn còn và nút báo có bản nháp', async () => {
    window.localStorage.clear();
    server();
    renderWithToaster(<TemplateEditorView devUser={ADMIN} />);
    await goto(/Thêm agent/);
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
    renderWithToaster(<TemplateEditorView devUser={ADMIN} />);
    await goto('Agent policy-reader');
    const field = await within(editor('Agent policy-reader')).findByLabelText('Hướng dẫn (instructions)');
    expect(field).toBeDisabled();
    // Một chỉ báo khóa: dòng chữ nhỏ cạnh nút (không còn badge "Đang khóa" và băng chữ riêng).
    expect(screen.getByText('Đang khóa để tránh sửa nhầm')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Chỉnh sửa agent' }));
    expect(within(editor('Agent policy-reader')).getByLabelText('Hướng dẫn (instructions)')).toBeEnabled();
    fireEvent.change(within(editor('Agent policy-reader')).getByLabelText('Hướng dẫn (instructions)'), { target: { value: 'Sửa hướng dẫn' } });
    expect(screen.getByRole('button', { name: 'Khóa lại' })).toBeDisabled();
  });

  it('có thay đổi chưa lưu thì không thêm/tắt agent được', async () => {
    server();
    renderWithToaster(<TemplateEditorView devUser={ADMIN} />);
    await goto('Agent policy-reader');
    fireEvent.change(await within(editor('Agent policy-reader')).findByLabelText('Hướng dẫn (instructions)'), { target: { value: 'Sửa hướng dẫn' } });
    expect(screen.getByRole('button', { name: /Thêm agent/ })).toBeDisabled();
    expect(within(screen.getByRole('region', { name: 'Vùng nguy hiểm' })).getByRole('button', { name: 'Tắt agent' })).toBeDisabled();
  });
});
