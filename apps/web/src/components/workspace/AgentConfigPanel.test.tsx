import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { renderWithToaster } from '../../test/renderWithToaster';
import { describe, expect, it, vi } from 'vitest';
import { AgentConfigPanel } from './AgentConfigPanel';
import { MANAGER } from '../../test/fixtures';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';

/** "Đã áp dụng…" / "Đã bật lại…" là thông báo đẩy (common/Toaster), nằm ngoài panel. */
const toasts = () => within(screen.getByRole('region', { name: 'Thông báo trạng thái' }));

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

const AGENTS = [{ agent_id: 'stock-analyst', name: 'Phân tích mẫu' }, { agent_id: 'policy-reader', name: 'Đọc quy định', description: 'Quy định kho' }];

/** Stub chung: đọc cấu hình `config`; lưu trả về cấu hình đã áp (v1). */
function stubConfig(config: object) {
  return stubFetch((url, init) => {
    if (url.includes('/configuration-revisions') && init?.method === 'POST') {
      const body = JSON.parse(String(init.body));
      return jsonResponse({ ...config, ...body, revision: 1, version: 1, status: 'applied', created_at: new Date().toISOString() }, 201);
    }
    if (url.includes('/api/v1/agents/stock-analyst/configuration')) return jsonResponse(config);
    return undefined;
  });
}

function renderPanel(props: { devUser?: string; onSaved?: () => void; onDirtyChange?: (dirty: boolean) => void } = {}) {
  return renderWithToaster(<AgentConfigPanel agentId="stock-analyst" devUser={props.devUser ?? MANAGER} agents={AGENTS}
    onSaved={props.onSaved ?? vi.fn()} onDirtyChange={props.onDirtyChange ?? vi.fn()} />);
}

describe('AgentConfigPanel', () => {
  it('chọn skill từ skill_options (tên + mô tả) và lưu skill_ids', async () => {
    const stub = stubConfig(CONFIG);
    const onSaved = vi.fn();
    renderPanel({ onSaved });

    fireEvent.click(await screen.findByRole('button', { name: 'Skill' }, { timeout: 3000 }));
    const skill = screen.getByRole('option', { name: /Rà soát tồn kho/ });
    expect(screen.getByText('Dùng khi cần rà soát tồn kho theo kho')).toBeInTheDocument();
    expect(skill).toHaveAttribute('aria-selected', 'false');
    fireEvent.click(skill);
    expect(within(screen.getByRole('list', { name: 'Skill đã chọn' })).getByText('Rà soát tồn kho')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Lưu và áp dụng' }));

    expect(await toasts().findByText(/Đã áp dụng v1/)).toBeInTheDocument();
    const [save] = stub.callsTo('/configuration-revisions');
    expect(save.body).toMatchObject({ skill_ids: ['stock-review'], tool_ids: ['metrics_query'], expected_version: 0 });
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
  });

  it('báo trang chứa khi có thay đổi chưa lưu, hết khi bỏ thay đổi', async () => {
    stubConfig(CONFIG);
    const onDirtyChange = vi.fn();
    renderPanel({ onDirtyChange });
    fireEvent.change(await screen.findByLabelText('Instructions', undefined, { timeout: 3000 }), { target: { value: 'Mới' } });
    await waitFor(() => expect(onDirtyChange).toHaveBeenLastCalledWith(true));
    fireEvent.click(screen.getByRole('button', { name: 'Bỏ thay đổi' }));
    await waitFor(() => expect(onDirtyChange).toHaveBeenLastCalledWith(false));
    expect(screen.getByLabelText('Instructions')).toHaveValue('Dùng tool để đọc số liệu.');
  });

  it('ô "Giao việc cho" liệt kê agent khác của danh bạ, không có chính agent đang sửa', async () => {
    const stub = stubConfig(CONFIG);
    renderPanel();
    fireEvent.click(await screen.findByRole('button', { name: 'Giao việc cho' }, { timeout: 3000 }));
    expect(screen.queryByRole('option', { name: /Phân tích mẫu/ })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('option', { name: /Đọc quy định/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Lưu và áp dụng' }));
    expect(await toasts().findByText(/Đã áp dụng v1/)).toBeInTheDocument();
    expect(stub.callsTo('/configuration-revisions')[0].body).toMatchObject({ delegate_agent_ids: ['policy-reader'] });
  });

  it('Spec 054 §8: chọn mức suy nghĩ của agent (trống = theo model trong catalog) và lưu reasoning_effort', async () => {
    const stub = stubConfig({ ...CONFIG, reasoning_effort: null, model_reasoning_efforts: { 'model-specialist': 'medium' } });
    renderPanel();
    // Thanh trượt ba mức (Thấp, Vừa, Cao): đang "Theo model" thì khóa; bỏ tích mới kéo được.
    const effort = await screen.findByRole('slider', { name: 'Mức suy nghĩ' }, { timeout: 3000 });
    expect(effort).toBeDisabled();
    expect(effort).toHaveAttribute('aria-valuetext', 'Vừa');
    expect(screen.queryByText('Tối thiểu')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('checkbox', { name: 'Theo model' }));
    fireEvent.change(effort, { target: { value: '2' } });
    expect(effort).toHaveAttribute('aria-valuetext', 'Cao');
    fireEvent.click(screen.getByRole('button', { name: 'Lưu và áp dụng' }));
    expect(await toasts().findByText(/Đã áp dụng v1/)).toBeInTheDocument();
    const [save] = stub.callsTo('/configuration-revisions');
    expect(save.body).toMatchObject({ reasoning_effort: 'high', expected_version: 0 });
  });

  it('trần số lượt gọi model kéo bằng thanh trượt tới trần platform; mặc định của agent hiện khi chưa đặt riêng', async () => {
    const stub = stubConfig({ ...CONFIG, budget: null, budget_ceilings: {
      max_model_steps: 120, max_tokens: 3000000, default_max_model_steps: 16, default_max_tokens: 400000 } });
    renderPanel();
    const steps = await screen.findByRole('slider', { name: 'Số lượt gọi model tối đa' }, { timeout: 3000 });
    expect(steps).toBeDisabled();
    expect(steps).toHaveAttribute('max', '120');
    expect(steps).toHaveAttribute('aria-valuetext', 'Mặc định: 16 lượt');
    fireEvent.click(screen.getByRole('checkbox', { name: 'Dùng mức mặc định (16 lượt)' }));
    // Spec 170 §13: nâng được trên mức mặc định (agent dùng máy tính cần nhiều lượt), không vượt trần platform.
    fireEvent.change(steps, { target: { value: '60' } });
    expect(steps).toHaveAttribute('aria-valuetext', '60 lượt');
    fireEvent.change(steps, { target: { value: '8' } });
    expect(steps).toHaveAttribute('aria-valuetext', '8 lượt');
    // Token: trần 3.000.000 → bước 10.000.
    expect(screen.getByRole('slider', { name: 'Token tối đa (vào + ra)' })).toHaveAttribute('step', '10000');
    fireEvent.click(screen.getByRole('button', { name: 'Lưu và áp dụng' }));
    expect(await toasts().findByText(/Đã áp dụng v1/)).toBeInTheDocument();
    const [save] = stub.callsTo('/configuration-revisions');
    expect(save.body).toMatchObject({ budget: { max_model_steps: 8 }, expected_version: 0 });
    expect((save.body as { budget: object }).budget).not.toHaveProperty('max_tokens');
  });

  it('Spec 065 §8: thiếu agent.configure thì form chỉ xem, không có nút sửa và không gọi /template-changes', async () => {
    const stub = stubConfig({ ...CONFIG, can_configure: false, can_propose: true });
    renderPanel();
    expect(await screen.findByLabelText('Instructions', undefined, { timeout: 3000 })).toBeDisabled();
    expect(screen.queryByRole('note')).not.toBeInTheDocument();
    // Chỉ xem: không có nút lưu/bỏ thay đổi/tắt agent, cũng không có dòng trạng thái lưu.
    for (const name of ['Lưu và áp dụng', 'Bỏ thay đổi', 'Tắt agent']) {
      expect(screen.queryByRole('button', { name })).not.toBeInTheDocument();
    }
    expect(screen.queryByText('Đã lưu, không có thay đổi')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Gửi yêu cầu duyệt' })).not.toBeInTheDocument();
    expect(stub.callsTo('/api/v1/template-changes')).toHaveLength(0);
  });

  it('lưu bị 403 thì báo thiếu quyền LƯU (agent.configure), không nhầm với thiếu quyền xem (agent.read)', async () => {
    stubFetch((url, init) => {
      if (url.includes('/configuration-revisions') && init?.method === 'POST') return errorResponse(403, 'forbidden', 'Không đủ quyền (viewer_denied).');
      if (url.includes('/api/v1/agents/stock-analyst/configuration')) return jsonResponse(CONFIG);
      return undefined;
    });
    renderPanel();
    fireEvent.change(await screen.findByLabelText('Instructions', undefined, { timeout: 3000 }), { target: { value: 'Mới' } });
    fireEvent.click(screen.getByRole('button', { name: 'Lưu và áp dụng' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Bạn không có quyền lưu cấu hình agent này');
    expect(screen.queryByText(/cần agent\.read/)).not.toBeInTheDocument();
  });

  it('ô Model chọn theo tên model thật, gộp các mục catalog trùng model và lưu đúng mã mục', async () => {
    const stub = stubConfig({ ...CONFIG, model_ref: 'model-specialist', model_catalog: ['model-coordinator', 'model-specialist', 'model-terra-a'],
      model_labels: { 'model-coordinator': 'gpt-5.6-luna', 'model-specialist': 'gpt-5.6-luna', 'model-terra-a': 'gpt-5.6-terra' } });
    renderPanel();
    const model = await screen.findByRole('button', { name: /^Model(: |$)/ }, { timeout: 3000 });
    expect(model).toHaveTextContent('gpt-5.6-luna');
    expect(model).not.toHaveTextContent('model-specialist');
    fireEvent.click(model);
    // Hai mã cùng trỏ về gpt-5.6-luna chỉ hiện một dòng; không hiện mã mục như tên agent.
    expect(screen.getAllByRole('option').map(option => option.textContent)).toEqual(['gpt-5.6-luna', 'gpt-5.6-terra']);
    fireEvent.click(screen.getByRole('option', { name: 'gpt-5.6-terra' }));
    fireEvent.click(screen.getByRole('button', { name: 'Lưu và áp dụng' }));
    expect(await toasts().findByText(/Đã áp dụng v1/)).toBeInTheDocument();
    expect(stub.callsTo('/configuration-revisions')[0].body).toMatchObject({ model_ref: 'model-terra-a' });
  });

  it('Spec 048: form sửa agent hiện quy ước chung chỉ đọc, không gửi khi lưu', async () => {
    const stub = stubConfig({ ...CONFIG, shared_instructions: '# Quy ước chung\n- Giờ Việt Nam (UTC+7).' });
    renderPanel();
    const shared = await screen.findByRole('region', { name: 'Quy ước chung của team' }, { timeout: 3000 });
    expect(shared).toHaveTextContent('Giờ Việt Nam (UTC+7).');
    expect(within(shared).queryByRole('textbox')).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Instructions'), { target: { value: 'Chỉ dẫn mới' } });
    fireEvent.click(screen.getByRole('button', { name: 'Lưu và áp dụng' }));
    expect(await toasts().findByText(/Đã áp dụng v1/)).toBeInTheDocument();
    const [save] = stub.callsTo('/configuration-revisions');
    expect(save.body).toMatchObject({ instructions: 'Chỉ dẫn mới' });
    expect(save.body).not.toHaveProperty('shared_instructions');
  });

  it('quy ước chung dùng phông chung của form (không <pre> monospace); văn bản dài thu gọn, bấm Xem thêm / Rút gọn', async () => {
    const long = Array.from({ length: 12 }, (_, index) => `- Quy ước số ${index + 1}`).join('\n');
    stubConfig({ ...CONFIG, shared_instructions: long });
    renderPanel();
    const shared = await screen.findByRole('region', { name: 'Quy ước chung của team' }, { timeout: 3000 });
    expect(shared.querySelector('pre')).toBeNull();
    const body = within(shared).getByText(/Quy ước số 1\b/);
    expect(body).toHaveClass('line-clamp-6');
    fireEvent.click(within(shared).getByRole('button', { name: 'Xem thêm' }));
    expect(body).not.toHaveClass('line-clamp-6');
    expect(within(shared).getByRole('button', { name: 'Rút gọn' })).toHaveAttribute('aria-expanded', 'true');
  });

  it('tool chọn trong tool đã bind của Template, kèm connector', async () => {
    const stub = stubConfig({ ...CONFIG, tool_ids: [], tool_catalog: ['metrics_query', 'ticket_lookup'], tool_options: [
      { tool_id: 'metrics_query', description: 'Đọc số liệu kho', connector: 'fixture_file', risk_tier: 'R' },
      { tool_id: 'ticket_lookup', description: 'Tra ticket bàn dịch vụ', connector: 'mcp', risk_tier: 'RX' },
    ] });
    renderPanel();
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
    expect(await toasts().findByText(/Đã áp dụng v1/)).toBeInTheDocument();
    const [save] = stub.callsTo('/configuration-revisions');
    expect(save.body).toMatchObject({ tool_ids: ['ticket_lookup'] });
  });

  it('Spec 039: phạm vi theo connector — đọc chọn trong phạm vi Template, ghi chỉ thu hẹp; gửi connector_scopes', async () => {
    const stub = stubConfig({ ...CONFIG, tool_ids: ['drive_read'], tool_catalog: ['drive_read'],
      connector_scopes: { 'google-workspace': { read: ['env:GSM_DRIVE_TRAM_SAC'], write: ['env:GSM_DRIVE_TRAM_SAC', 'env:GSM_DRIVE_BAO_CAO'] } },
      scope_options: [{ connector_id: 'google-workspace', kind: 'folders',
        read_refs: ['env:GSM_DRIVE_ROOT', 'env:GSM_DRIVE_QUY_DINH_CHUNG', 'env:GSM_DRIVE_TRAM_SAC'],
        write_refs: ['env:GSM_DRIVE_TRAM_SAC', 'env:GSM_DRIVE_BAO_CAO'] }] });
    renderPanel();
    expect(await screen.findByRole('region', { name: 'Phạm vi tài nguyên' }, { timeout: 3000 })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Đọc (folders)' }));
    fireEvent.click(screen.getByRole('option', { name: /env:GSM_DRIVE_QUY_DINH_CHUNG/ }));
    const writes = screen.getByRole('list', { name: 'Ghi (folders) đã chọn' });
    fireEvent.click(within(writes).getByRole('button', { name: 'Bỏ env:GSM_DRIVE_BAO_CAO' }));
    fireEvent.click(screen.getByRole('button', { name: 'Lưu và áp dụng' }));
    expect(await toasts().findByText(/Đã áp dụng v1/)).toBeInTheDocument();
    const [save] = stub.callsTo('/configuration-revisions');
    expect(save.body).toMatchObject({ connector_scopes: { 'google-workspace': {
      read: ['env:GSM_DRIVE_TRAM_SAC', 'env:GSM_DRIVE_QUY_DINH_CHUNG'], write: ['env:GSM_DRIVE_TRAM_SAC'] } } });
  });

  it('Spec 047: agent dùng phạm vi mặc định của Template; sửa chip thành phạm vi riêng, Dùng mặc định bỏ phạm vi riêng', async () => {
    const fallback = { read: ['env:GSM_DRIVE_ROOT'], write: ['env:GSM_DRIVE_BAO_CAO'] };
    const stub = stubConfig({ ...CONFIG, tool_ids: ['drive_read'], tool_catalog: ['drive_read'], connector_scopes: {},
      scope_options: [{ connector_id: 'google-workspace', kind: 'folders', default: fallback, uses_default: true,
        read_refs: ['env:GSM_DRIVE_TRAM_SAC', 'env:GSM_DRIVE_ROOT'], write_refs: ['env:GSM_DRIVE_BAO_CAO'] }] });
    renderPanel();
    const region = await screen.findByRole('region', { name: 'Phạm vi tài nguyên' }, { timeout: 3000 });
    expect(region).toHaveTextContent('Đang dùng phạm vi mặc định của Template. Sửa ở đây thì agent có phạm vi riêng.');
    const reads = () => screen.getByRole('list', { name: 'Đọc (folders) đã chọn' });
    expect(within(reads()).getByText('env:GSM_DRIVE_ROOT')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Dùng phạm vi mặc định/ })).not.toBeInTheDocument();
    // Bỏ chip mặc định = agent có phạm vi riêng (bản sao mặc định đã sửa), nút Dùng mặc định hiện ra.
    fireEvent.click(within(reads()).getByRole('button', { name: 'Bỏ env:GSM_DRIVE_ROOT' }));
    fireEvent.click(screen.getByRole('button', { name: 'Đọc (folders)' }));
    fireEvent.click(screen.getByRole('option', { name: /env:GSM_DRIVE_TRAM_SAC/ }));
    expect(region).toHaveTextContent('Agent có phạm vi riêng');
    const back = screen.getByRole('button', { name: 'Dùng phạm vi mặc định của Template cho connector google-workspace' });
    fireEvent.click(back);
    expect(region).toHaveTextContent('Đang dùng phạm vi mặc định của Template');
    expect(screen.getByRole('button', { name: 'Lưu và áp dụng' })).toBeDisabled(); // về đúng bản đang áp dụng
    // Sửa lại rồi lưu: body có phạm vi riêng (bỏ đọc, ghi giữ như mặc định).
    fireEvent.click(within(reads()).getByRole('button', { name: 'Bỏ env:GSM_DRIVE_ROOT' }));
    fireEvent.click(screen.getByRole('button', { name: 'Lưu và áp dụng' }));
    expect(await toasts().findByText(/Đã áp dụng v1/)).toBeInTheDocument();
    const [save] = stub.callsTo('/configuration-revisions');
    expect(save.body).toMatchObject({ connector_scopes: { 'google-workspace': {
      read: [], write: ['env:GSM_DRIVE_BAO_CAO'] } } });
  });

  it('Spec 163 §2: agent không giới hạn thư mục (khai trong Template) — nói rõ, lưu giữ nguyên, chọn thư mục là giới hạn lại', async () => {
    const stub = stubConfig({ ...CONFIG, tool_ids: ['drive_read'], tool_catalog: ['drive_read'],
      connector_scopes: { 'google-workspace': { read: [], write: [], unrestricted: true } },
      scope_options: [{ connector_id: 'google-workspace', kind: 'folders', unrestricted: true,
        read_refs: ['env:GSM_DRIVE_TRAM_SAC'], write_refs: [] }] });
    renderPanel();
    const region = await screen.findByRole('region', { name: 'Phạm vi tài nguyên' }, { timeout: 3000 });
    expect(region).toHaveTextContent('Không giới hạn thư mục (khai trong Template)');
    expect(region).toHaveTextContent('Chọn thư mục ở đây là giới hạn lại.');
    fireEvent.change(screen.getByDisplayValue('Dùng tool để đọc số liệu.'), { target: { value: 'Dùng tool.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Lưu và áp dụng' }));
    expect(await toasts().findByText(/Đã áp dụng v1/)).toBeInTheDocument();
    expect(stub.callsTo('/configuration-revisions')[0].body).toMatchObject({ connector_scopes: { 'google-workspace': {
      unrestricted: true } } });
    fireEvent.click(screen.getByRole('button', { name: 'Đọc (folders)' }));
    fireEvent.click(screen.getByRole('option', { name: /env:GSM_DRIVE_TRAM_SAC/ }));
    expect(region).not.toHaveTextContent('Không giới hạn thư mục');
  });

  it('Spec 039: Template không có phạm vi thì không hiện mục phạm vi và body không có connector_scopes', async () => {
    const stub = stubConfig(CONFIG);
    renderPanel();
    const instructions = await screen.findByDisplayValue('Dùng tool để đọc số liệu.', {}, { timeout: 3000 });
    expect(screen.queryByRole('region', { name: 'Phạm vi tài nguyên' })).not.toBeInTheDocument();
    fireEvent.change(instructions, { target: { value: 'Dùng tool.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Lưu và áp dụng' }));
    expect(await toasts().findByText(/Đã áp dụng v1/)).toBeInTheDocument();
    const [save] = stub.callsTo('/configuration-revisions');
    expect(save.body).not.toHaveProperty('connector_scopes');
  });

  it('403 khi đọc cấu hình: nói rõ không có quyền xem và ai cấp được', async () => {
    stubFetch((url) => url.includes('/configuration') ? errorResponse(403, 'forbidden', 'Không đủ quyền') : undefined);
    renderPanel({ devUser: 'user-sample-no-role' });
    expect(await screen.findByRole('alert')).toHaveTextContent('Người quản trị hoặc người giám sát agent có thể cấp quyền');
  });

  it('Spec 014: agent đã tắt hiện trạng thái, bật lại gửi status và báo trang chứa đọc lại danh bạ', async () => {
    const stub = stubFetch((url, init) => {
      if (url.includes('/status') && init?.method === 'POST') {
        return jsonResponse({ agent_id: 'stock-analyst', template_version: 8, disabled: false, revision: 2 });
      }
      if (url.includes('/api/v1/agents/stock-analyst/configuration')) return jsonResponse({ ...CONFIG, disabled: true, template_version: 7 });
      return undefined;
    });
    const onSaved = vi.fn();
    renderPanel({ onSaved });
    expect(await screen.findByText(/Agent đang tắt/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Bật lại agent' }));
    expect(await toasts().findByText(/Đã bật lại agent/)).toHaveTextContent('Template v8');
    const [status] = stub.callsTo('/status');
    expect(status.body).toEqual({ expected_template_version: 7, disabled: false });
    expect(onSaved).toHaveBeenCalled();
  });
});
