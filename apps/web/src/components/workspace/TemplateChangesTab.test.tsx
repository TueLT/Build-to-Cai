import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { renderWithToaster } from '../../test/renderWithToaster';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AdminView } from './AdminView';
import { TemplateChangesTab } from './TemplateChangesTab';
import { WithDirectory } from '../../test/fixtures';
import { Toaster } from '../common/Toaster';
import { jsonResponse, stubFetch } from '../../test/apiStub';

/** Dữ liệu tổng hợp theo contract `/api/v1/template-changes` (Spec 058); không phải dữ liệu thật. */
const ADMIN = 'user-sample-admin';
const DIRECTOR = 'user-sample-director';
const T0 = '2026-10-05T08:00:00Z';

function change(id: string, overrides: Record<string, unknown> = {}) {
  return {
    proposal_id: id, revision: 1, expected_version: 0, run_id: `run_${id}`, status: 'pending', title: 'Sửa role reviewer',
    summary: 'Đổi tên cho rõ', operation: 'role.update', target: 'reviewer',
    body: { title: 'Chuyên viên rà soát (mới)', expected_template_version: 2 }, base_template_version: 2,
    gate_action: 'role.manage', requester_id: DIRECTOR, requester_name: 'Giám đốc khu vực', created_at: T0, expires_at: T0,
    updated_at: T0, decision: null, result: null, can_decide: true, ...overrides,
  };
}

const LIST = {
  can_propose: false,
  items: [
    change('tcr_1'),
    change('tcr_2', { status: 'failed', can_decide: false, decision: { actor_id: ADMIN, choice: 'approve', comment: null, created_at: T0 },
      result: { template_version: null, code: 'template_changed', message: 'Template đã có version mới.' } }),
  ],
};

const ROLES = {
  org_id: 'org-sample', template_version: 2, can_manage: false, can_propose: true,
  roles: [{ role_id: 'reviewer', title: 'Chuyên viên rà soát', responsibilities: '', reports_to: null,
    permissions: [{ action: 'source.read', resource: 'tool:metrics_query' }] }],
};

function handler(url: string, init?: RequestInit) {
  if (url.includes('/api/v1/approvals/') && init?.method === 'POST') {
    return jsonResponse({ decision_id: 'd1', proposal_id: 'tcr_1', proposal_revision: 1, choice: 'approve', processing_status: 'accepted' }, 202);
  }
  if (url.includes('/api/v1/template-changes')) {
    if (init?.method === 'POST') return jsonResponse({ proposal_id: 'tcr_9', run_id: 'run_tcr_9', status: 'pending', title: 'Sửa role reviewer' }, 201);
    return jsonResponse(LIST);
  }
  if (url.includes('/api/v1/admin/roles')) return jsonResponse(ROLES);
  return undefined;
}

describe('TemplateChangesTab', () => {
  it('Spec 058 §11: yêu cầu sửa agent hiện bảng trước/sau thay vì bắt đọc JSON; null = theo model / trần chung', async () => {
    const agentChange = change('tcr_a', { title: 'Sửa cấu hình agent stock-analyst', operation: 'agent.configure', target: 'stock-analyst',
      gate_action: 'agent.configure', body: { reasoning_effort: 'high' },
      changes: [
        { field: 'reasoning_effort', before: null, after: 'high' },
        { field: 'budget.max_model_steps', before: null, after: 8 },
        { field: 'budget.max_tokens', before: 400000, after: 200000 },
      ] });
    stubFetch((url) => url.includes('/api/v1/template-changes') ? jsonResponse({ can_propose: false, items: [agentChange] }) : undefined);
    render(<WithDirectory><TemplateChangesTab devUser={ADMIN} /></WithDirectory>);
    const card = await screen.findByRole('article', { name: 'Sửa cấu hình agent Phân tích mẫu' });
    const table = within(card).getByRole('table', { name: 'Các trường thay đổi' });
    const row = (name: string) => within(within(table).getByRole('rowheader', { name }).closest('tr') as HTMLElement);
    expect(row('Mức suy nghĩ').getAllByRole('cell').map(cell => cell.textContent)).toEqual(['Theo model', 'Cao']);
    expect(row('Số lượt gọi model tối đa').getAllByRole('cell').map(cell => cell.textContent)).toEqual(['Trần chung', '8']);
    expect(row('Token tối đa (vào + ra)').getAllByRole('cell').map(cell => cell.textContent))
      .toEqual(['400.000', '200.000']);
  });

  it('văn bản dài (instructions) hiện đầy đủ dòng bị xóa/thêm, không cắt ở 160 ký tự; xem được toàn bộ hoặc chỉ chỗ thay đổi', async () => {
    const same = Array.from({ length: 10 }, (_, i) => `Quy tắc chung số ${i + 1}`);
    const before = [...same, 'Trả lời đầy đủ, kèm công thức.'].join('\n');
    const after = [...same, 'Trả lời ngắn gọn, chi tiết để trong thread.'].join('\n');
    const agentChange = change('tcr_i', { title: 'Sửa cấu hình agent stock-analyst', operation: 'agent.configure', target: 'stock-analyst',
      gate_action: 'agent.configure', summary: 'A01 trả lời dài quá', body: {},
      changes: [{ field: 'instructions', before, after }] });
    stubFetch((url) => url.includes('/api/v1/template-changes') ? jsonResponse({ can_propose: false, items: [agentChange] }) : undefined);
    render(<WithDirectory><TemplateChangesTab devUser={ADMIN} /></WithDirectory>);
    const card = await screen.findByRole('article', { name: 'Sửa cấu hình agent Phân tích mẫu' });
    expect(within(card).getByText('A01 trả lời dài quá')).toBeInTheDocument();
    expect(within(card).getByText('Trả lời đầy đủ, kèm công thức.')).toBeInTheDocument();
    expect(within(card).getByText('Trả lời ngắn gọn, chi tiết để trong thread.')).toBeInTheDocument();
    // Mặc định hiện toàn bộ nội dung (cuộn được) kèm tổng số dòng thêm/xóa.
    expect(within(card).getByText('Quy tắc chung số 1')).toBeInTheDocument();
    expect(within(card).getByText('Quy tắc chung số 10')).toBeInTheDocument();
    expect(within(card).getByText(/1 dòng thêm · 1 dòng xóa \(bản cũ 11 dòng\)/)).toBeInTheDocument();
    // Chuyển sang chỉ chỗ thay đổi: dòng không đổi xa chỗ sửa được gập lại.
    fireEvent.click(within(card).getByRole('button', { name: 'Chỉ xem chỗ thay đổi' }));
    expect(within(card).queryByText('Quy tắc chung số 1')).not.toBeInTheDocument();
    expect(within(card).getByText('Quy tắc chung số 10')).toBeInTheDocument();
    expect(within(card).getByText('8 dòng không đổi')).toBeInTheDocument();
    fireEvent.click(within(card).getByRole('button', { name: 'Xem toàn bộ nội dung' }));
    expect(within(card).getByText('Quy tắc chung số 1')).toBeInTheDocument();
  });

  it('không ghi lý do thì nói rõ; thao tác không có bảng trước/sau thì cho mở nội dung gửi (JSON)', async () => {
    stubFetch((url) => url.includes('/api/v1/template-changes')
      ? jsonResponse({ can_propose: false, items: [change('tcr_n', { summary: '' })] }) : undefined);
    render(<WithDirectory><TemplateChangesTab devUser={ADMIN} /></WithDirectory>);
    const [card] = await screen.findAllByRole('article', { name: 'Sửa role reviewer' });
    expect(within(card).getByText('Người gửi không ghi lý do')).toBeInTheDocument();
    expect(within(card).getByText('Nội dung gửi (JSON)')).toBeInTheDocument();
  });

  it('hiện yêu cầu chờ duyệt, nội dung, lý do và lỗi áp; lọc mặc định "Chờ duyệt"', async () => {
    const stub = stubFetch(handler);
    render(<WithDirectory><TemplateChangesTab devUser={ADMIN} /></WithDirectory>);
    const [pending] = await screen.findAllByRole('article', { name: 'Sửa role reviewer' });
    expect(within(pending).getByText('Chờ duyệt')).toBeInTheDocument();
    // Admin cần thấy lý do người gửi để quyết định; tab không có đoạn ghi chú dài ở đầu.
    expect(within(pending).getByText('Lý do của người gửi')).toBeInTheDocument();
    expect(within(pending).getByText('Đổi tên cho rõ')).toBeInTheDocument();
    expect(screen.queryByText(/Thay đổi Template do người không có quyền ghi gửi lên/)).not.toBeInTheDocument();
    expect(screen.getByText('Áp thất bại (template_changed): Template đã có version mới.')).toBeInTheDocument();
    expect(stub.callsTo('/api/v1/template-changes')[0].url).toContain('status=pending');
  });

  it('Duyệt gửi decision qua route approval chung với revision + expected_version', async () => {
    const stub = stubFetch(handler);
    renderWithToaster(<WithDirectory><TemplateChangesTab devUser={ADMIN} /></WithDirectory>);
    fireEvent.click((await screen.findAllByRole('button', { name: 'Duyệt' }))[0]);
    await waitFor(() => expect(stub.callsTo('/api/v1/approvals/tcr_1/decisions')).toHaveLength(1));
    expect(stub.callsTo('/api/v1/approvals/tcr_1/decisions')[0].body).toMatchObject({
      proposal_revision: 1, expected_version: 0, choice: 'approve' });
    expect(await within(screen.getByRole('region', { name: 'Thông báo trạng thái' })).findByText(/Đã ghi quyết định/)).toBeInTheDocument();
  });

  it('Từ chối mở hộp thoại nhập lý do; không có lý do thì không xác nhận được, có thì gửi reject kèm lý do', async () => {
    const stub = stubFetch(handler);
    render(<WithDirectory><TemplateChangesTab devUser={ADMIN} /></WithDirectory>);
    // Thẻ không còn ô ghi chú sẵn: ghi chú chỉ xuất hiện khi bấm Từ chối.
    expect(await screen.findByRole('button', { name: 'Từ chối' })).toBeInTheDocument();
    expect(screen.queryByLabelText(/^Lý do từ chối/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Từ chối' }));
    const dialog = await screen.findByRole('dialog');
    const confirm = within(dialog).getByRole('button', { name: 'Xác nhận từ chối' });
    expect(confirm).toBeDisabled();
    expect(stub.callsTo('/api/v1/approvals/tcr_1/decisions')).toHaveLength(0);
    // Admin biết vì sao nút bị khóa: dòng nhắc nói lý do là bắt buộc, đổi sang nhắc nhẹ khi đã nhập.
    expect(within(dialog).getByText('Cần nhập lý do để từ chối — người gửi sẽ đọc lý do này.')).toBeInTheDocument();
    fireEvent.change(within(dialog).getByLabelText(/^Lý do từ chối/), { target: { value: 'Giữ tên cũ' } });
    expect(confirm).toBeEnabled();
    expect(within(dialog).queryByText(/Cần nhập lý do để từ chối/)).not.toBeInTheDocument();
    fireEvent.click(confirm);
    await waitFor(() => expect(stub.callsTo('/api/v1/approvals/tcr_1/decisions')[0]?.body).toMatchObject({
      choice: 'reject', comment: 'Giữ tên cũ' }));
  });

  it('Duyệt gửi ngay, không hỏi ghi chú; thẻ không còn JSON "Nội dung thay đổi"', async () => {
    const stub = stubFetch(handler);
    render(<WithDirectory><TemplateChangesTab devUser={ADMIN} /></WithDirectory>);
    await screen.findAllByRole('button', { name: 'Duyệt' });
    expect(screen.queryByText('Nội dung thay đổi')).not.toBeInTheDocument();
    fireEvent.click(screen.getAllByRole('button', { name: 'Duyệt' })[0]);
    await waitFor(() => expect(stub.callsTo('/api/v1/approvals/tcr_1/decisions')[0]?.body).toMatchObject({
      choice: 'approve', comment: null }));
  });

  it('yêu cầu do agent gửi thay requester hiện tên agent (không hiện id) ở mục "Gửi qua"', async () => {
    stubFetch((url, init) => url.includes('/api/v1/template-changes') && init?.method !== 'POST'
      ? jsonResponse({ can_propose: false, items: [change('tcr_7', { via_agent_id: 'sample-orchestrator' })] })
      : handler(url, init));
    render(<WithDirectory><TemplateChangesTab devUser={ADMIN} /></WithDirectory>);
    expect(await screen.findByText('agent Điều phối mẫu trong cuộc trò chuyện')).toBeInTheDocument();
    expect(screen.queryByText(/sample-orchestrator/)).not.toBeInTheDocument();
  });

  it('người gửi thấy yêu cầu của mình nhưng không có nút duyệt', async () => {
    stubFetch((url, init) => url.includes('/api/v1/template-changes') && init?.method !== 'POST'
      ? jsonResponse({ can_propose: true, items: [change('tcr_1', { can_decide: false })] })
      : handler(url, init));
    render(<WithDirectory><TemplateChangesTab devUser={DIRECTOR} /></WithDirectory>);
    expect(await screen.findByText('Yêu cầu của bạn: người khác phải duyệt.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Duyệt' })).not.toBeInTheDocument();
  });
});

// Spec 065 §8: UI 058 tháo bằng cờ; các test này bật cờ để hành vi cũ vẫn được kiểm tới đợt xóa code.
const flags = vi.hoisted(() => ({ templateChangeRequestsUi: false }));
vi.mock('../../lib/features', () => ({ get TEMPLATE_CHANGE_REQUESTS_UI() { return flags.templateChangeRequestsUi; } }));

describe('Role & quyền ở chế độ gửi yêu cầu', () => {
  beforeEach(() => { flags.templateChangeRequestsUi = true; });
  afterEach(() => { flags.templateChangeRequestsUi = false; });

  it('chỉ có can_propose: nút Sửa mở form, "Gửi yêu cầu duyệt" gọi POST /template-changes kèm lý do', async () => {
    const stub = stubFetch(handler);
    // "Đã gửi yêu cầu" là thông báo đẩy (common/Toaster), gắn kèm như ở main.tsx.
    render(<WithDirectory><AdminView devUser={DIRECTOR} /><Toaster /></WithDirectory>);
    fireEvent.click(screen.getByRole('tab', { name: 'Role & quyền' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Danh sách' })); // tab mở ở chế độ Ma trận
    expect(await screen.findByText(/Bạn không sửa trực tiếp được/)).toBeInTheDocument();
    const table = await screen.findByRole('table', { name: 'Role & quyền của org' });
    fireEvent.click(within(within(table).getByText('reviewer').closest('tr')!).getByRole('button', { name: 'Sửa' }));
    fireEvent.change(await screen.findByLabelText('Chức danh'), { target: { value: 'Chuyên viên rà soát (mới)' } });
    // Lý do bắt buộc khi gửi yêu cầu.
    expect(screen.getByRole('button', { name: 'Gửi yêu cầu duyệt' })).toBeDisabled();
    fireEvent.change(screen.getByLabelText('Lý do (admin sẽ đọc)'), { target: { value: 'Đổi tên cho rõ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Gửi yêu cầu duyệt' }));
    await waitFor(() => expect(stub.callsTo('/api/v1/template-changes').some((call) => call.method === 'POST')).toBe(true));
    const posted = stub.callsTo('/api/v1/template-changes').find((call) => call.method === 'POST')!;
    expect(posted.body).toMatchObject({ operation: 'role.update', target: 'reviewer', summary: 'Đổi tên cho rõ',
      body: { title: 'Chuyên viên rà soát (mới)', expected_template_version: 2 } });
    expect(stub.callsTo('/api/v1/admin/roles/reviewer')).toHaveLength(0);
    expect(await screen.findByText(/Đã gửi yêu cầu, chờ admin duyệt/)).toBeInTheDocument();
  });

  it('xóa role khi chỉ gửi yêu cầu: nói rõ chỉ xóa sau khi duyệt, lý do bắt buộc và gửi kèm', async () => {
    const stub = stubFetch(handler);
    render(<WithDirectory><AdminView devUser={DIRECTOR} /></WithDirectory>);
    fireEvent.click(screen.getByRole('tab', { name: 'Role & quyền' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Danh sách' })); // tab mở ở chế độ Ma trận
    const table = await screen.findByRole('table', { name: 'Role & quyền của org' });
    fireEvent.click(within(within(table).getByText('reviewer').closest('tr')!).getByRole('button', { name: 'Xóa' }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/role chỉ bị xóa sau khi được duyệt/)).toBeInTheDocument();
    const submit = within(dialog).getByRole('button', { name: 'Gửi yêu cầu duyệt' });
    expect(submit).toBeDisabled();
    fireEvent.change(within(dialog).getByLabelText('Lý do (admin sẽ đọc)'), { target: { value: 'Role không còn dùng' } });
    fireEvent.click(submit);
    await waitFor(() => expect(stub.callsTo('/api/v1/template-changes').some((call) => call.method === 'POST')).toBe(true));
    const posted = stub.callsTo('/api/v1/template-changes').find((call) => call.method === 'POST')!;
    expect(posted.body).toMatchObject({ operation: 'role.delete', target: 'reviewer', summary: 'Role không còn dùng' });
  });
});

describe('TemplateChangesTab — đang tải', () => {
  it('đang tải: skeleton thẻ yêu cầu trong vùng aria-busy; tải xong thì thay bằng thẻ thật', async () => {
    stubFetch(handler);
    const { container } = render(<WithDirectory><TemplateChangesTab devUser={ADMIN} /></WithDirectory>);
    const busy = container.querySelector('[aria-busy="true"]')!;
    expect(busy).not.toBeNull();
    expect(busy.querySelectorAll('.skeleton').length).toBeGreaterThan(0);
    expect(within(busy as HTMLElement).queryByRole('status')).toBeNull();
    expect(await screen.findAllByRole('article')).toHaveLength(2);
    expect(container.querySelector('[aria-busy="true"]')).toBeNull();
    expect(container.querySelector('.skeleton')).toBeNull();
  });
});
