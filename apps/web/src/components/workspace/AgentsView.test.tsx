import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AgentsView } from './AgentsView';
import { MANAGER } from '../../test/fixtures';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';

const AGENT = { agent_id: 'stock-analyst', name: 'Phân tích mẫu', description: 'Phân tích', role: 'Specialist',
  applied_revision: 0, pending_revision: null };

const CONFIG = {
  ...AGENT, version: 0, instructions: 'Dùng tool để đọc số liệu.', model_ref: 'model-specialist', model_catalog: ['model-specialist'],
  model_labels: {}, delegate_agent_ids: [], tool_ids: ['metrics_query'], tool_catalog: ['metrics_query'],
  skill_ids: [], skill_catalog: ['stock-review', 'ticket-triage'],
  skill_options: [
    { skill_id: 'stock-review', name: 'Rà soát tồn kho', description: 'Dùng khi cần rà soát tồn kho theo kho' },
    { skill_id: 'ticket-triage', name: 'Phân loại phiếu', description: 'Dùng khi phân loại phiếu' },
  ],
};

/** Điền đủ 3 mục của lý do; trả về chuỗi được ghép gửi cho admin. */
function fillReason(dialog: HTMLElement, what: string, why = 'Lý do thử nghiệm', impact = 'Không ảnh hưởng ai') {
  fireEvent.change(within(dialog).getByLabelText('Thay đổi gì'), { target: { value: what } });
  fireEvent.change(within(dialog).getByLabelText('Vì sao cần đổi'), { target: { value: why } });
  fireEvent.change(within(dialog).getByLabelText('Ảnh hưởng'), { target: { value: impact } });
  return `Thay đổi gì: ${what}\nVì sao cần đổi: ${why}\nẢnh hưởng: ${impact}`;
}

// Spec 065 §8: UI của Spec 058 tháo bằng cờ; test của 058 bật cờ để hành vi cũ vẫn được kiểm tới đợt xóa code.
const flags = vi.hoisted(() => ({ templateChangeRequestsUi: false }));
vi.mock('../../lib/features', () => ({ get TEMPLATE_CHANGE_REQUESTS_UI() { return flags.templateChangeRequestsUi; } }));
afterEach(() => { flags.templateChangeRequestsUi = false; });

describe('AgentsView', () => {
  it('Spec 065 §8: có template.propose nhưng UI 058 đã tháo → form chỉ xem, không tab "Yêu cầu của tôi", không gọi /template-changes', async () => {
    const config = { ...CONFIG, can_configure: false, can_propose: true };
    const stub = stubFetch((url) => {
      if (url.includes('/api/v1/template-changes')) return jsonResponse({ items: [], can_propose: true });
      if (url.includes('/api/v1/agents/stock-analyst/configuration')) return jsonResponse(config);
      if (url.includes('/api/v1/agents')) return jsonResponse({ items: [AGENT], next_cursor: null });
      if (url.includes('/memory')) return jsonResponse({ agent_id: 'stock-analyst', items: [], limits: { index_path: '/memories/MEMORY.md', max_lines: 200, max_chars: 25600 } });
      return undefined;
    });
    render(<AgentsView devUser={MANAGER} />);
    expect(await screen.findByText(/Bạn chỉ xem được agent này/, undefined, { timeout: 3000 })).toHaveTextContent('gửi ticket');
    expect(screen.getByLabelText('Instructions')).toBeDisabled();
    expect(screen.queryByRole('button', { name: 'Gửi yêu cầu duyệt' })).not.toBeInTheDocument();
    expect(screen.queryByRole('tab', { name: /Yêu cầu của tôi/ })).not.toBeInTheDocument();
    expect(stub.callsTo('/api/v1/template-changes')).toHaveLength(0);
  });

  it('chọn skill từ skill_options (tên + mô tả) và lưu skill_ids', async () => {
    const stub = stubFetch((url, init) => {
      if (url.includes('/configuration-revisions') && init?.method === 'POST') {
        const body = JSON.parse(String(init.body));
        return jsonResponse({ ...CONFIG, ...body, revision: 1, version: 1, status: 'applied', created_at: new Date().toISOString() }, 201);
      }
      if (url.includes('/api/v1/agents/stock-analyst/configuration')) return jsonResponse(CONFIG);
      if (url.includes('/api/v1/agents')) return jsonResponse({ items: [AGENT], next_cursor: null });
      if (url.includes('/memory')) return jsonResponse({ agent_id: 'stock-analyst', items: [], limits: { index_path: '/memories/MEMORY.md', max_lines: 200, max_chars: 25600 } });
      return undefined;
    });
    const onSaved = vi.fn();
    render(<AgentsView devUser={MANAGER} onSaved={onSaved} />);

    fireEvent.click(await screen.findByRole('button', { name: 'Skill' }, { timeout: 3000 }));
    const skill = screen.getByRole('option', { name: /Rà soát tồn kho/ });
    expect(screen.getByText('Dùng khi cần rà soát tồn kho theo kho')).toBeInTheDocument();
    expect(skill).toHaveAttribute('aria-selected', 'false');
    fireEvent.click(skill);
    expect(within(screen.getByRole('list', { name: 'Skill đã chọn' })).getByText('Rà soát tồn kho')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Lưu và áp dụng' }));

    expect(await screen.findByRole('status')).toHaveTextContent('Đã áp dụng v1');
    const [save] = stub.callsTo('/configuration-revisions');
    expect(save.body).toMatchObject({ skill_ids: ['stock-review'], tool_ids: ['metrics_query'], expected_version: 0 });
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
  });

  it('Spec 058: không có agent.configure mà có template.propose → Lưu gửi yêu cầu duyệt, không ghi trực tiếp', async () => {
    flags.templateChangeRequestsUi = true;
    const config = { ...CONFIG, can_configure: false, can_propose: true };
    const stub = stubFetch((url, init) => {
      if (url.includes('/api/v1/template-changes') && init?.method === 'POST') {
        return jsonResponse({ proposal_id: 'tcr_1', run_id: 'run_tcr_1', status: 'pending', title: 'Sửa cấu hình agent stock-analyst' }, 201);
      }
      if (url.includes('/api/v1/agents/stock-analyst/configuration')) return jsonResponse(config);
      if (url.includes('/api/v1/agents')) return jsonResponse({ items: [AGENT], next_cursor: null });
      if (url.includes('/memory')) return jsonResponse({ agent_id: 'stock-analyst', items: [], limits: { index_path: '/memories/MEMORY.md', max_lines: 200, max_chars: 25600 } });
      return undefined;
    });
    render(<AgentsView devUser={MANAGER} onSaved={vi.fn()} />);
    // Không còn banner hướng dẫn và nút "Mở chat thử".
    await screen.findByLabelText('Instructions', undefined, { timeout: 3000 });
    expect(screen.queryByRole('note')).not.toBeInTheDocument();
    expect(screen.queryByText(/Bạn không sửa trực tiếp được agent này/)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Mở chat thử' })).not.toBeInTheDocument();
    expect(screen.queryByText(/Chưa có thay đổi nào/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Đã lưu/)).not.toBeInTheDocument();
    // Ô lý do không còn nằm cuối form: chỉ có trong hộp xác nhận.
    expect(screen.queryByLabelText('Thay đổi gì')).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Instructions'), { target: { value: 'Hướng dẫn mới' } });
    fireEvent.change(screen.getByLabelText('Tên agent'), { target: { value: 'Phân tích mới' } });
    fireEvent.click(screen.getByRole('button', { name: 'Gửi yêu cầu duyệt' }));
    // Bấm gửi chỉ mở hộp xác nhận: liệt kê đúng các trường đã đổi, chưa gọi API.
    const dialog = await screen.findByRole('dialog', { name: 'Gửi yêu cầu sửa agent Phân tích mẫu' });
    const table = within(dialog).getByRole('table');
    expect(within(table).getAllByRole('rowheader').map(cell => cell.textContent)).toEqual(['Tên', 'Instructions']);
    expect(stub.callsTo('/api/v1/template-changes').filter(call => call.method === 'POST')).toHaveLength(0);
    // Lý do bắt buộc.
    const send = within(dialog).getByRole('button', { name: 'Gửi yêu cầu' });
    expect(send).toBeDisabled();
    const reason = fillReason(dialog, 'Cần ngắn gọn hơn');
    fireEvent.click(send);
    expect(await screen.findByRole('status')).toHaveTextContent('Đã gửi yêu cầu cho admin duyệt');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    const [request] = stub.callsTo('/api/v1/template-changes').filter(call => call.method === 'POST');
    expect(request.body).toMatchObject({ operation: 'agent.configure', target: 'stock-analyst', summary: reason,
      body: { instructions: 'Hướng dẫn mới', name: 'Phân tích mới', expected_version: 0 } });
    expect(stub.callsTo('/configuration-revisions')).toHaveLength(0);
  });

  it('Spec 058: hộp xác nhận "Quay lại sửa" không gửi và giữ nguyên thay đổi trong form', async () => {
    flags.templateChangeRequestsUi = true;
    const config = { ...CONFIG, can_configure: false, can_propose: true };
    const stub = stubFetch((url) => {
      if (url.includes('/api/v1/template-changes')) return jsonResponse({ items: [], can_propose: true });
      if (url.includes('/api/v1/agents/stock-analyst/configuration')) return jsonResponse(config);
      if (url.includes('/api/v1/agents')) return jsonResponse({ items: [AGENT], next_cursor: null });
      if (url.includes('/memory')) return jsonResponse({ agent_id: 'stock-analyst', items: [], limits: { index_path: '/memories/MEMORY.md', max_lines: 200, max_chars: 25600 } });
      return undefined;
    });
    render(<AgentsView devUser={MANAGER} />);
    fireEvent.change(await screen.findByLabelText('Instructions', undefined, { timeout: 3000 }), { target: { value: 'Hướng dẫn mới' } });
    fireEvent.click(screen.getByRole('button', { name: 'Gửi yêu cầu duyệt' }));
    fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Quay lại sửa' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.getByLabelText('Instructions')).toHaveValue('Hướng dẫn mới');
    expect(stub.callsTo('/api/v1/template-changes').filter(call => call.method === 'POST')).toHaveLength(0);
  });

  it('Spec 058: tắt agent ở chế độ gửi yêu cầu cũng qua hộp xác nhận, kèm lý do', async () => {
    flags.templateChangeRequestsUi = true;
    const config = { ...CONFIG, can_configure: false, can_propose: true, disabled: false, template_version: 3 };
    const stub = stubFetch((url, init) => {
      if (url.includes('/api/v1/template-changes') && init?.method === 'POST') {
        return jsonResponse({ proposal_id: 'tcr_2', run_id: 'run_tcr_2', status: 'pending', title: 'Tắt agent stock-analyst' }, 201);
      }
      if (url.includes('/api/v1/template-changes')) return jsonResponse({ items: [], can_propose: true });
      if (url.includes('/api/v1/agents/stock-analyst/configuration')) return jsonResponse(config);
      if (url.includes('/api/v1/agents')) return jsonResponse({ items: [AGENT], next_cursor: null });
      if (url.includes('/memory')) return jsonResponse({ agent_id: 'stock-analyst', items: [], limits: { index_path: '/memories/MEMORY.md', max_lines: 200, max_chars: 25600 } });
      return undefined;
    });
    render(<AgentsView devUser={MANAGER} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Tắt agent' }, { timeout: 3000 }));
    const dialog = await screen.findByRole('dialog', { name: 'Gửi yêu cầu tắt agent Phân tích mẫu' });
    expect(within(dialog).getByRole('rowheader')).toHaveTextContent('Trạng thái');
    expect(stub.callsTo('/api/v1/template-changes').filter(call => call.method === 'POST')).toHaveLength(0);
    // Người không rành: đổi sang viết tự do, phần đã điền ở 3 mục được mang theo.
    fireEvent.change(within(dialog).getByLabelText('Thay đổi gì'), { target: { value: 'Tắt agent' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Không rõ điền thế nào? Viết tự do' }));
    const free = within(dialog).getByRole('textbox');
    expect(free).toHaveValue('Thay đổi gì: Tắt agent');
    expect(within(dialog).getByRole('button', { name: 'Gửi yêu cầu' })).toBeEnabled();
    const reason = 'Tạm dừng để rà soát';
    fireEvent.change(free, { target: { value: reason } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Gửi yêu cầu' }));
    expect(await screen.findByRole('status')).toHaveTextContent('Đã gửi yêu cầu cho admin duyệt');
    const [request] = stub.callsTo('/api/v1/template-changes').filter(call => call.method === 'POST');
    expect(request.body).toMatchObject({ operation: 'agent.set_status', target: 'stock-analyst', summary: reason,
      body: { expected_template_version: 3, disabled: true } });
  });

  it('Spec 058 §12: được gửi yêu cầu thì luôn có tab "Yêu cầu của tôi", chưa gửi lần nào thì nói cách gửi', async () => {
    flags.templateChangeRequestsUi = true;
    const config = { ...CONFIG, can_configure: false, can_propose: true };
    stubFetch((url) => {
      if (url.includes('/api/v1/template-changes')) return jsonResponse({ items: [], can_propose: true });
      if (url.includes('/api/v1/agents/stock-analyst/configuration')) return jsonResponse(config);
      if (url.includes('/api/v1/agents')) return jsonResponse({ items: [AGENT], next_cursor: null });
      if (url.includes('/memory')) return jsonResponse({ agent_id: 'stock-analyst', items: [], limits: { index_path: '/memories/MEMORY.md', max_lines: 200, max_chars: 25600 } });
      return undefined;
    });
    render(<AgentsView devUser={MANAGER} />);
    fireEvent.click(await screen.findByRole('tab', { name: /Yêu cầu của tôi \(0\)/ }, { timeout: 3000 }));
    expect(screen.getByRole('tab', { name: /Yêu cầu của tôi \(0\)/ })).toHaveAttribute('aria-selected', 'true');
    expect(await screen.findByText(/Bạn chưa gửi yêu cầu nào/)).toBeInTheDocument();
  });

  it('Spec 054 §8: chọn mức suy nghĩ của agent (trống = theo model trong catalog) và lưu reasoning_effort', async () => {
    const config = { ...CONFIG, reasoning_effort: null, model_reasoning_efforts: { 'model-specialist': 'medium' } };
    const stub = stubFetch((url, init) => {
      if (url.includes('/configuration-revisions') && init?.method === 'POST') {
        const body = JSON.parse(String(init.body));
        return jsonResponse({ ...config, ...body, revision: 1, version: 1, status: 'applied', created_at: new Date().toISOString() }, 201);
      }
      if (url.includes('/api/v1/agents/stock-analyst/configuration')) return jsonResponse(config);
      if (url.includes('/api/v1/agents')) return jsonResponse({ items: [AGENT], next_cursor: null });
      if (url.includes('/memory')) return jsonResponse({ agent_id: 'stock-analyst', items: [], limits: { index_path: '/memories/MEMORY.md', max_lines: 200, max_chars: 25600 } });
      return undefined;
    });
    render(<AgentsView devUser={MANAGER} onSaved={vi.fn()} />);
    // Thanh trượt ba mức (Thấp, Vừa, Cao): đang "Theo model" thì khóa; bỏ tích mới kéo được.
    const effort = await screen.findByRole('slider', { name: 'Mức suy nghĩ (reasoning effort)' }, { timeout: 3000 });
    expect(effort).toBeDisabled();
    expect(effort).toHaveAttribute('aria-valuetext', 'Vừa');
    expect(screen.queryByText('Tối thiểu')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('checkbox', { name: 'Theo model (Vừa)' }));
    fireEvent.change(effort, { target: { value: '2' } });
    expect(effort).toHaveAttribute('aria-valuetext', 'Cao');
    fireEvent.click(screen.getByRole('button', { name: 'Lưu và áp dụng' }));
    expect(await screen.findByRole('status')).toHaveTextContent('Đã áp dụng v1');
    const [save] = stub.callsTo('/configuration-revisions');
    expect(save.body).toMatchObject({ reasoning_effort: 'high', expected_version: 0 });
  });

  it('Spec 058 §11: trần số lượt gọi model kéo bằng thanh trượt, tối đa bằng trần chung; bỏ tích mới đặt được', async () => {
    const config = { ...CONFIG, budget: null, budget_ceilings: { max_model_steps: 16, max_tokens: 400000 } };
    const stub = stubFetch((url, init) => {
      if (url.includes('/configuration-revisions') && init?.method === 'POST') {
        const body = JSON.parse(String(init.body));
        return jsonResponse({ ...config, ...body, revision: 1, version: 1, status: 'applied', created_at: new Date().toISOString() }, 201);
      }
      if (url.includes('/api/v1/agents/stock-analyst/configuration')) return jsonResponse(config);
      if (url.includes('/api/v1/agents')) return jsonResponse({ items: [AGENT], next_cursor: null });
      if (url.includes('/memory')) return jsonResponse({ agent_id: 'stock-analyst', items: [], limits: { index_path: '/memories/MEMORY.md', max_lines: 200, max_chars: 25600 } });
      return undefined;
    });
    render(<AgentsView devUser={MANAGER} onSaved={vi.fn()} />);
    const steps = await screen.findByRole('slider', { name: 'Số lượt gọi model tối đa' }, { timeout: 3000 });
    expect(steps).toBeDisabled();
    expect(steps).toHaveAttribute('max', '16');
    expect(steps).toHaveAttribute('aria-valuetext', 'Trần chung: 16 lượt');
    fireEvent.click(screen.getByRole('checkbox', { name: 'Dùng trần chung (16 lượt)' }));
    fireEvent.change(steps, { target: { value: '8' } });
    expect(steps).toHaveAttribute('aria-valuetext', '8 lượt');
    // Token: trần 400.000 → bước 10.000.
    expect(screen.getByRole('slider', { name: 'Token tối đa (vào + ra)' })).toHaveAttribute('step', '10000');
    fireEvent.click(screen.getByRole('button', { name: 'Lưu và áp dụng' }));
    expect(await screen.findByRole('status')).toHaveTextContent('Đã áp dụng v1');
    const [save] = stub.callsTo('/configuration-revisions');
    expect(save.body).toMatchObject({ budget: { max_model_steps: 8 }, expected_version: 0 });
    expect((save.body as { budget: object }).budget).not.toHaveProperty('max_tokens');
  });

  it('Spec 058 §12: gửi yêu cầu xong nói rõ đã chuyển cho ai duyệt và hiện trạng thái trong "Yêu cầu của tôi"', async () => {
    flags.templateChangeRequestsUi = true;
    const config = { ...CONFIG, can_configure: false, can_propose: true, reasoning_effort: null, budget: null,
      budget_ceilings: { max_model_steps: 16, max_tokens: 400000 } };
    const admin = { principal_id: 'user-fleet-admin', display_name: 'Quản trị org Green SM' };
    const mine = { proposal_id: 'tcr_1', revision: 1, expected_version: 0, run_id: 'run_tcr_1', status: 'pending',
      title: 'Sửa cấu hình agent stock-analyst', summary: '', operation: 'agent.configure', target: 'stock-analyst', body: {},
      base_template_version: 2, gate_action: 'agent.configure', requester_id: MANAGER, requester_name: 'Trưởng kho',
      created_at: '2026-10-06T08:00:00Z', expires_at: '2026-10-07T08:00:00Z', updated_at: '2026-10-06T08:00:00Z',
      decision: null, result: null, can_decide: false, approvers: [admin], changes: [] };
    let sent = false;
    stubFetch((url, init) => {
      if (url.includes('/api/v1/template-changes') && init?.method === 'POST') {
        sent = true;
        return jsonResponse({ proposal_id: 'tcr_1', run_id: 'run_tcr_1', status: 'pending', title: mine.title, approvers: [admin] }, 201);
      }
      if (url.includes('/api/v1/template-changes')) return jsonResponse({ items: sent ? [mine] : [], can_propose: true });
      if (url.includes('/api/v1/agents/stock-analyst/configuration')) return jsonResponse(config);
      if (url.includes('/api/v1/agents')) return jsonResponse({ items: [AGENT], next_cursor: null });
      if (url.includes('/memory')) return jsonResponse({ agent_id: 'stock-analyst', items: [], limits: { index_path: '/memories/MEMORY.md', max_lines: 200, max_chars: 25600 } });
      return undefined;
    });
    render(<AgentsView devUser={MANAGER} />);
    // Người dùng lưu qua trình sửa (không lưu trực tiếp được): có ô lý do, và câu xác nhận nêu rõ người duyệt.
    fireEvent.change(await screen.findByLabelText('Instructions', undefined, { timeout: 3000 }), { target: { value: 'Hướng dẫn mới' } });
    fireEvent.click(screen.getByRole('button', { name: 'Gửi yêu cầu duyệt' }));
    const dialog = await screen.findByRole('dialog');
    const reason = fillReason(dialog, 'Cần ngắn gọn hơn');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Gửi yêu cầu' }));
    expect(await screen.findByRole('status')).toHaveTextContent('Đã chuyển cho Quản trị org Green SM (user-fleet-admin) duyệt');
    // Thông báo ở đầu form có nút mở danh sách yêu cầu (form đã về cấu hình hiện hành).
    expect(within(screen.getByRole('status')).getByRole('button', { name: 'Xem yêu cầu của tôi' })).toBeInTheDocument();
    // Xác nhận cũng hiện ngay cạnh nút ở thanh dưới (người dùng bấm nút ở đó, đầu trang có thể nằm ngoài khung nhìn).
    expect(screen.getAllByText(/Đã chuyển cho Quản trị org Green SM/)).toHaveLength(2);
    // Yêu cầu nằm ở tab riêng: tab xuất hiện kèm số yêu cầu, bấm vào mới thấy danh sách; bấm lại tab Agent thì trình sửa hiện lại, panel yêu cầu ẩn.
    fireEvent.click(await screen.findByRole('tab', { name: /Yêu cầu của tôi \(1\)/ }, { timeout: 3000 }));
    const section = await screen.findByRole('region', { name: 'Yêu cầu của tôi' }, { timeout: 3000 });
    expect(within(section).getByText('Sửa cấu hình agent stock-analyst')).toBeInTheDocument();
    expect(within(section).getByText(/Đang chờ Quản trị org Green SM duyệt/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('tab', { name: /^Agent/ }));
    expect(screen.getByLabelText('Instructions')).toBeVisible();
    expect(screen.queryByRole('region', { name: 'Yêu cầu của tôi' })).not.toBeInTheDocument();
  });

  it('Spec 058: agent còn yêu cầu đang chờ duyệt thì khóa nút gửi và nói rõ chờ ai; hết chờ thì gửi lại được', async () => {
    flags.templateChangeRequestsUi = true;
    const config = { ...CONFIG, can_configure: false, can_propose: true, reasoning_effort: null, budget: null,
      budget_ceilings: { max_model_steps: 16, max_tokens: 400000 } };
    const admin = { principal_id: 'user-fleet-admin', display_name: 'Quản trị org Green SM' };
    let status = 'pending';
    const mine = () => ({ proposal_id: 'tcr_1', revision: 1, expected_version: 0, run_id: 'run_tcr_1', status,
      title: 'Sửa cấu hình agent stock-analyst', summary: '', operation: 'agent.configure', target: 'stock-analyst', body: {},
      base_template_version: 2, gate_action: 'agent.configure', requester_id: MANAGER, requester_name: 'Trưởng kho',
      created_at: '2026-10-06T08:00:00Z', expires_at: '2026-10-07T08:00:00Z', updated_at: '2026-10-06T08:00:00Z',
      decision: null, result: null, can_decide: false, approvers: [admin], changes: [] });
    stubFetch((url) => {
      if (url.includes('/api/v1/template-changes')) return jsonResponse({ items: [mine()], can_propose: true });
      if (url.includes('/api/v1/agents/stock-analyst/configuration')) return jsonResponse(config);
      if (url.includes('/api/v1/agents')) return jsonResponse({ items: [AGENT], next_cursor: null });
      if (url.includes('/memory')) return jsonResponse({ agent_id: 'stock-analyst', items: [], limits: { index_path: '/memories/MEMORY.md', max_lines: 200, max_chars: 25600 } });
      return undefined;
    });
    render(<AgentsView devUser={MANAGER} />);
    fireEvent.change(await screen.findByLabelText('Instructions', undefined, { timeout: 3000 }), { target: { value: 'Hướng dẫn mới' } });
    const submit = screen.getByRole('button', { name: 'Gửi yêu cầu duyệt' });
    await waitFor(() => expect(submit).toBeDisabled());
    expect(screen.getAllByText(/Đang chờ Quản trị org Green SM duyệt yêu cầu trước/).length).toBeGreaterThan(0);
  });

  it('không lưu được cũng không gửi yêu cầu được (thiếu agent.configure và template.propose): form chỉ xem, có giải thích', async () => {
    const config = { ...CONFIG, can_configure: false, can_propose: false };
    stubFetch((url) => {
      if (url.includes('/api/v1/template-changes')) return jsonResponse({ items: [], can_propose: false });
      if (url.includes('/api/v1/agents/stock-analyst/configuration')) return jsonResponse(config);
      if (url.includes('/api/v1/agents')) return jsonResponse({ items: [AGENT], next_cursor: null });
      if (url.includes('/memory')) return jsonResponse({ agent_id: 'stock-analyst', items: [], limits: { index_path: '/memories/MEMORY.md', max_lines: 200, max_chars: 25600 } });
      return undefined;
    });
    render(<AgentsView devUser={MANAGER} />);
    expect(await screen.findByText(/Bạn chỉ xem được agent này/, undefined, { timeout: 3000 })).toBeInTheDocument();
    expect(screen.getByLabelText('Instructions')).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Lưu và áp dụng' })).toBeDisabled();
    expect(screen.getByText('Chỉ xem')).toBeInTheDocument();
  });

  it('lưu bị 403 thì báo thiếu quyền LƯU (agent.configure), không nhầm với thiếu quyền xem (agent.read)', async () => {
    stubFetch((url, init) => {
      if (url.includes('/configuration-revisions') && init?.method === 'POST') return errorResponse(403, 'forbidden', 'Không đủ quyền (viewer_denied).');
      if (url.includes('/api/v1/agents/stock-analyst/configuration')) return jsonResponse(CONFIG);
      if (url.includes('/api/v1/agents')) return jsonResponse({ items: [AGENT], next_cursor: null });
      if (url.includes('/memory')) return jsonResponse({ agent_id: 'stock-analyst', items: [], limits: { index_path: '/memories/MEMORY.md', max_lines: 200, max_chars: 25600 } });
      return undefined;
    });
    render(<AgentsView devUser={MANAGER} />);
    fireEvent.change(await screen.findByLabelText('Instructions', undefined, { timeout: 3000 }), { target: { value: 'Mới' } });
    fireEvent.click(screen.getByRole('button', { name: 'Lưu và áp dụng' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Bạn không có quyền lưu cấu hình agent này');
    expect(screen.queryByText(/cần agent\.read/)).not.toBeInTheDocument();
  });

  it('Spec 058 §12: chỉ một đường gửi yêu cầu (trình sửa tại chỗ); không có nút/form riêng, người có quyền ghi thấy nút Lưu', async () => {
    stubFetch((url) => {
      if (url.includes('/api/v1/template-changes')) return jsonResponse({ items: [], can_propose: false });
      if (url.includes('/api/v1/agents/stock-analyst/configuration')) return jsonResponse(CONFIG);
      if (url.includes('/api/v1/agents')) return jsonResponse({ items: [AGENT], next_cursor: null });
      if (url.includes('/memory')) return jsonResponse({ agent_id: 'stock-analyst', items: [], limits: { index_path: '/memories/MEMORY.md', max_lines: 200, max_chars: 25600 } });
      return undefined;
    });
    render(<AgentsView devUser={MANAGER} />);
    await screen.findByRole('heading', { name: 'Phân tích mẫu' }, { timeout: 3000 });
    expect(screen.queryByRole('button', { name: 'Gửi yêu cầu sửa agent' })).not.toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Yêu cầu của tôi' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Lưu và áp dụng' })).toBeInTheDocument();
  });

  it('ô Model chọn theo tên model thật, gộp các mục catalog trùng model và lưu đúng mã mục', async () => {
    const config = { ...CONFIG, model_ref: 'model-specialist', model_catalog: ['model-coordinator', 'model-specialist', 'model-terra-a'],
      model_labels: { 'model-coordinator': 'gpt-5.6-luna', 'model-specialist': 'gpt-5.6-luna', 'model-terra-a': 'gpt-5.6-terra' } };
    const stub = stubFetch((url, init) => {
      if (url.includes('/configuration-revisions') && init?.method === 'POST') {
        const body = JSON.parse(String(init.body));
        return jsonResponse({ ...config, ...body, revision: 1, version: 1, status: 'applied', created_at: new Date().toISOString() }, 201);
      }
      if (url.includes('/api/v1/agents/stock-analyst/configuration')) return jsonResponse(config);
      if (url.includes('/api/v1/agents')) return jsonResponse({ items: [AGENT], next_cursor: null });
      if (url.includes('/memory')) return jsonResponse({ agent_id: 'stock-analyst', items: [], limits: { index_path: '/memories/MEMORY.md', max_lines: 200, max_chars: 25600 } });
      return undefined;
    });
    render(<AgentsView devUser={MANAGER} onSaved={vi.fn()} />);
    const model = await screen.findByRole('button', { name: 'Model' }, { timeout: 3000 });
    expect(model).toHaveTextContent('gpt-5.6-luna');
    expect(model).not.toHaveTextContent('model-specialist');
    fireEvent.click(model);
    // Hai mã cùng trỏ về gpt-5.6-luna chỉ hiện một dòng; không hiện mã mục như tên agent.
    expect(screen.getAllByRole('option').map(option => option.textContent)).toEqual(['gpt-5.6-luna', 'gpt-5.6-terra']);
    fireEvent.click(screen.getByRole('option', { name: 'gpt-5.6-terra' }));
    fireEvent.click(screen.getByRole('button', { name: 'Lưu và áp dụng' }));
    expect(await screen.findByRole('status')).toHaveTextContent('Đã áp dụng v1');
    expect(stub.callsTo('/configuration-revisions')[0].body).toMatchObject({ model_ref: 'model-terra-a' });
  });

  it('thiếu memory.read thì ẩn cả mục Memory (không hiện tiêu đề hay thông báo thiếu quyền); form vẫn dùng được', async () => {
    stubFetch((url) => {
      if (url.includes('/api/v1/agents/stock-analyst/configuration')) return jsonResponse(CONFIG);
      if (url.includes('/api/v1/agents/stock-analyst/memory')) return errorResponse(403, 'forbidden', 'Không đủ quyền');
      if (url.includes('/api/v1/agents')) return jsonResponse({ items: [AGENT], next_cursor: null });
      return undefined;
    });
    render(<AgentsView devUser={MANAGER} />);
    await screen.findByRole('form', { name: 'Sửa cấu hình agent' }, { timeout: 3000 });
    await waitFor(() => expect(screen.queryByTestId('agent-memory-no-access')).not.toBeInTheDocument());
    expect(screen.queryByRole('heading', { name: 'Memory' })).not.toBeInTheDocument();
    expect(screen.queryByText(/memory\.read/)).not.toBeInTheDocument();
  });

  it('Spec 048: form sửa agent hiện quy ước chung chỉ đọc, không gửi khi lưu', async () => {
    const config = { ...CONFIG, shared_instructions: '# Quy ước chung\n- Giờ Việt Nam (UTC+7).' };
    const stub = stubFetch((url, init) => {
      if (url.includes('/configuration-revisions') && init?.method === 'POST') {
        const body = JSON.parse(String(init.body));
        return jsonResponse({ ...config, ...body, revision: 1, version: 1, status: 'applied', created_at: new Date().toISOString() }, 201);
      }
      if (url.includes('/api/v1/agents/stock-analyst/configuration')) return jsonResponse(config);
      if (url.includes('/api/v1/agents')) return jsonResponse({ items: [AGENT], next_cursor: null });
      if (url.includes('/memory')) return jsonResponse({ agent_id: 'stock-analyst', items: [], limits: { index_path: '/memories/MEMORY.md', max_lines: 200, max_chars: 25600 } });
      return undefined;
    });
    render(<AgentsView devUser={MANAGER} onSaved={vi.fn()} />);
    const shared = await screen.findByRole('region', { name: 'Quy ước chung của team' }, { timeout: 3000 });
    expect(shared).toHaveTextContent('Giờ Việt Nam (UTC+7).');
    expect(within(shared).queryByRole('textbox')).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Instructions'), { target: { value: 'Chỉ dẫn mới' } });
    fireEvent.click(screen.getByRole('button', { name: 'Lưu và áp dụng' }));
    expect(await screen.findByRole('status')).toHaveTextContent('Đã áp dụng v1');
    const [save] = stub.callsTo('/configuration-revisions');
    expect(save.body).toMatchObject({ instructions: 'Chỉ dẫn mới' });
    expect(save.body).not.toHaveProperty('shared_instructions');
  });

  it('tool chọn trong tool đã bind của Template, kèm connector', async () => {
    const config = { ...CONFIG, tool_ids: [], tool_catalog: ['metrics_query', 'ticket_lookup'], tool_options: [
      { tool_id: 'metrics_query', description: 'Đọc số liệu kho', connector: 'fixture_file', risk_tier: 'R' },
      { tool_id: 'ticket_lookup', description: 'Tra ticket bàn dịch vụ', connector: 'mcp', risk_tier: 'RX' },
    ] };
    const stub = stubFetch((url, init) => {
      if (url.includes('/configuration-revisions') && init?.method === 'POST') {
        const body = JSON.parse(String(init.body));
        return jsonResponse({ ...config, ...body, revision: 1, version: 1, status: 'applied', created_at: new Date().toISOString() }, 201);
      }
      if (url.includes('/api/v1/agents/stock-analyst/configuration')) return jsonResponse(config);
      if (url.includes('/api/v1/agents')) return jsonResponse({ items: [AGENT], next_cursor: null });
      if (url.includes('/memory')) return jsonResponse({ agent_id: 'stock-analyst', items: [], limits: { index_path: '/memories/MEMORY.md', max_lines: 200, max_chars: 25600 } });
      return undefined;
    });
    render(<AgentsView devUser={MANAGER} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Tools' }, { timeout: 3000 }));
    const tool = screen.getByRole('option', { name: /ticket_lookup/ });
    expect(screen.getByText('MCP — Tra ticket bàn dịch vụ')).toBeInTheDocument();
    expect(screen.getByText('Đọc số liệu kho')).toBeInTheDocument();
    fireEvent.click(tool);
    fireEvent.click(screen.getByRole('option', { name: /metrics_query/ }));
    // Mục đã chọn hiện thành chip; bỏ chip thì bỏ luôn tool khỏi cấu hình.
    const chips = screen.getByRole('list', { name: 'Tools đã chọn' });
    expect(within(chips).getByText('ticket_lookup')).toBeInTheDocument();
    fireEvent.click(within(chips).getByRole('button', { name: 'Bỏ metrics_query' }));
    expect(within(chips).queryByText('metrics_query')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Lưu và áp dụng' }));
    expect(await screen.findByRole('status')).toHaveTextContent('Đã áp dụng v1');
    const [save] = stub.callsTo('/configuration-revisions');
    expect(save.body).toMatchObject({ tool_ids: ['ticket_lookup'] });
  });

  it('Spec 039: phạm vi theo connector — đọc chọn trong phạm vi Template, ghi chỉ thu hẹp; gửi connector_scopes', async () => {
    const config = { ...CONFIG, tool_ids: ['drive_read'], tool_catalog: ['drive_read'],
      connector_scopes: { 'google-workspace': { read: ['env:GSM_DRIVE_TRAM_SAC'], write: ['env:GSM_DRIVE_TRAM_SAC', 'env:GSM_DRIVE_BAO_CAO'] } },
      scope_options: [{ connector_id: 'google-workspace', kind: 'folders',
        read_refs: ['env:GSM_DRIVE_ROOT', 'env:GSM_DRIVE_QUY_DINH_CHUNG', 'env:GSM_DRIVE_TRAM_SAC'],
        write_refs: ['env:GSM_DRIVE_TRAM_SAC', 'env:GSM_DRIVE_BAO_CAO'] }] };
    const stub = stubFetch((url, init) => {
      if (url.includes('/configuration-revisions') && init?.method === 'POST') {
        const body = JSON.parse(String(init.body));
        return jsonResponse({ ...config, ...body, revision: 1, version: 1, status: 'applied', created_at: new Date().toISOString() }, 201);
      }
      if (url.includes('/api/v1/agents/stock-analyst/configuration')) return jsonResponse(config);
      if (url.includes('/api/v1/agents')) return jsonResponse({ items: [AGENT], next_cursor: null });
      if (url.includes('/memory')) return jsonResponse({ agent_id: 'stock-analyst', items: [], limits: { index_path: '/memories/MEMORY.md', max_lines: 200, max_chars: 25600 } });
      return undefined;
    });
    render(<AgentsView devUser={MANAGER} />);
    expect(await screen.findByRole('region', { name: 'Phạm vi tài nguyên' }, { timeout: 3000 })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Đọc (folders)' }));
    fireEvent.click(screen.getByRole('option', { name: /env:GSM_DRIVE_QUY_DINH_CHUNG/ }));
    const writes = screen.getByRole('list', { name: 'Ghi (folders) đã chọn' });
    fireEvent.click(within(writes).getByRole('button', { name: 'Bỏ env:GSM_DRIVE_BAO_CAO' }));
    fireEvent.click(screen.getByRole('button', { name: 'Lưu và áp dụng' }));
    expect(await screen.findByRole('status')).toHaveTextContent('Đã áp dụng v1');
    const [save] = stub.callsTo('/configuration-revisions');
    expect(save.body).toMatchObject({ connector_scopes: { 'google-workspace': {
      read: ['env:GSM_DRIVE_TRAM_SAC', 'env:GSM_DRIVE_QUY_DINH_CHUNG'], write: ['env:GSM_DRIVE_TRAM_SAC'] } } });
  });

  it('Spec 039: Template không có phạm vi thì không hiện mục phạm vi và body không có connector_scopes', async () => {
    const stub = stubFetch((url, init) => {
      if (url.includes('/configuration-revisions') && init?.method === 'POST') {
        const body = JSON.parse(String(init.body));
        return jsonResponse({ ...CONFIG, ...body, revision: 1, version: 1, status: 'applied', created_at: new Date().toISOString() }, 201);
      }
      if (url.includes('/api/v1/agents/stock-analyst/configuration')) return jsonResponse(CONFIG);
      if (url.includes('/api/v1/agents')) return jsonResponse({ items: [AGENT], next_cursor: null });
      if (url.includes('/memory')) return jsonResponse({ agent_id: 'stock-analyst', items: [], limits: { index_path: '/memories/MEMORY.md', max_lines: 200, max_chars: 25600 } });
      return undefined;
    });
    render(<AgentsView devUser={MANAGER} />);
    const instructions = await screen.findByDisplayValue('Dùng tool để đọc số liệu.', {}, { timeout: 3000 });
    expect(screen.queryByRole('region', { name: 'Phạm vi tài nguyên' })).not.toBeInTheDocument();
    fireEvent.change(instructions, { target: { value: 'Dùng tool.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Lưu và áp dụng' }));
    expect(await screen.findByRole('status')).toHaveTextContent('Đã áp dụng v1');
    const [save] = stub.callsTo('/configuration-revisions');
    expect(save.body).not.toHaveProperty('connector_scopes');
  });

  it('403 khi đọc cấu hình: nói rõ thiếu agent.read', async () => {
    stubFetch((url) => url.includes('/configuration') ? errorResponse(403, 'forbidden', 'Không đủ quyền')
      : url.includes('/api/v1/agents') ? jsonResponse({ items: [AGENT], next_cursor: null }) : undefined);
    render(<AgentsView devUser="user-sample-no-role" />);
    expect(await screen.findByRole('alert')).toHaveTextContent('cần agent.read');
  });

  it('Spec 014: không có agent.create (403) thì không hiện nút Tạo agent', async () => {
    stubFetch((url) => url.includes('/creation-options') ? errorResponse(403, 'forbidden', 'Không đủ quyền')
      : url.includes('/api/v1/agents/stock-analyst/configuration') ? jsonResponse(CONFIG)
      : url.includes('/api/v1/agents') ? jsonResponse({ items: [AGENT], next_cursor: null }) : undefined);
    render(<AgentsView devUser="user-sample-reviewer-1" />);
    await screen.findByRole('form', { name: 'Sửa cấu hình agent' });
    expect(screen.queryByRole('button', { name: 'Tạo agent' })).not.toBeInTheDocument();
  });

  it('Spec 014: form tạo agent chỉ gồm lựa chọn API trả về và gửi đúng body', async () => {
    const options = {
      template_version: 4, supervisor_roles: ['ops-manager'], model_catalog: ['model-specialist'], model_labels: {},
      default_model_ref: 'model-specialist',
      tool_options: [{ tool_id: 'metrics_query', description: 'Đọc số liệu', connector: 'fixture_file', risk_tier: 'R' }],
      corpus_options: [], skill_options: [], effect_options: [],
      delegate_options: [{ agent_id: 'policy-reader', name: 'Đọc quy định', description: 'Quy định kho' }],
      parent_options: [{ agent_id: 'sample-orchestrator', name: 'Điều phối', description: '' }],
      shared_instructions: '# Quy ước chung\n- Số liệu chỉ lấy từ tool.',
    };
    const stub = stubFetch((url, init) => {
      if (url.includes('/creation-options')) return jsonResponse(options);
      if (url.endsWith('/api/v1/agents') && init?.method === 'POST') {
        return jsonResponse({ agent_id: 'kho-moi', template_version: 5, disabled: false, revision: 0 }, 201);
      }
      if (url.includes('/api/v1/agents/stock-analyst/configuration')) return jsonResponse(CONFIG);
      if (url.includes('/api/v1/agents/kho-moi/configuration')) return jsonResponse({ ...CONFIG, agent_id: 'kho-moi' });
      if (url.includes('/api/v1/agents')) return jsonResponse({ items: [AGENT], next_cursor: null });
      if (url.includes('/memory')) return jsonResponse({ agent_id: 'stock-analyst', items: [], limits: { index_path: '/memories/MEMORY.md', max_lines: 200, max_chars: 25600 } });
      return undefined;
    });
    const onSaved = vi.fn();
    render(<AgentsView devUser={MANAGER} onSaved={onSaved} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Tạo agent' }));
    const form = screen.getByRole('form', { name: 'Tạo agent mới' });
    // Spec 048: quy ước chung của Template hiện chỉ đọc, không phải trường của body tạo agent.
    const shared = within(form).getByRole('region', { name: 'Quy ước chung của team' });
    expect(shared).toHaveTextContent('Số liệu chỉ lấy từ tool.');
    expect(within(shared).queryByRole('textbox')).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/ID agent/), { target: { value: 'kho-moi' } });
    fireEvent.change(screen.getByLabelText('Tên agent'), { target: { value: 'Kho mới' } });
    fireEvent.change(screen.getByLabelText('Chuyên môn'), { target: { value: 'Tra cứu' } });
    fireEvent.change(screen.getByLabelText('Instructions'), { target: { value: 'Chỉ dẫn' } });
    fireEvent.click(screen.getByRole('button', { name: 'Tools' }));
    expect(screen.queryByRole('option', { name: /ticket_lookup/ })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('option', { name: /metrics_query/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Giao việc cho' }));
    fireEvent.click(screen.getByRole('option', { name: /Đọc quy định/ }));
    fireEvent.submit(form);
    expect(await screen.findByRole('status')).toHaveTextContent('Đã tạo agent kho-moi (Template v5).');
    const [created] = stub.calls.filter(call => call.method === 'POST');
    expect(created.body).toMatchObject({ expected_template_version: 4, member_id: 'kho-moi', supervisor_role: 'ops-manager',
      model_ref: 'model-specialist', tools: ['metrics_query'], delegates: ['policy-reader'], reports_to: null });
    expect(created.body).not.toHaveProperty('shared_instructions');
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
  });

  it('Spec 014: agent đã tắt hiện trạng thái, không mở chat thử, bật lại gửi status', async () => {
    const disabled = { ...CONFIG, disabled: true, template_version: 7 };
    const stub = stubFetch((url, init) => {
      if (url.includes('/status') && init?.method === 'POST') {
        return jsonResponse({ agent_id: 'stock-analyst', template_version: 8, disabled: false, revision: 2 });
      }
      if (url.includes('/creation-options')) return errorResponse(403, 'forbidden', 'Không đủ quyền');
      if (url.includes('/api/v1/agents/stock-analyst/configuration')) return jsonResponse(disabled);
      if (url.includes('/api/v1/agents')) return jsonResponse({ items: [{ ...AGENT, disabled: true }], next_cursor: null });
      if (url.includes('/memory')) return jsonResponse({ agent_id: 'stock-analyst', items: [], limits: { index_path: '/memories/MEMORY.md', max_lines: 200, max_chars: 25600 } });
      return undefined;
    });
    render(<AgentsView devUser={MANAGER} />);
    expect(await screen.findByText(/Agent đang tắt/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Bật lại agent' }));
    expect(await screen.findByRole('status')).toHaveTextContent('Đã bật lại agent (Template v8).');
    const [status] = stub.callsTo('/status');
    expect(status.body).toEqual({ expected_template_version: 7, disabled: false });
  });

  it('demo_configuration_only: báo môi trường không cho sửa cấu hình', async () => {
    stubFetch((url) => url.includes('/api/v1/agents')
      ? errorResponse(403, 'demo_configuration_only', 'Config editor chỉ bật ở local/test/demo') : undefined);
    render(<AgentsView devUser={MANAGER} />);
    expect(await screen.findByRole('alert')).toHaveTextContent('chỉ bật ở local/test/demo');
  });
});
