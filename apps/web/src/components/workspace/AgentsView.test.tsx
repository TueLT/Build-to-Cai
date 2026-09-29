import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { AgentsView } from './AgentsView';
import { MANAGER } from '../../test/fixtures';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';

const AGENT = { agent_id: 'stock-analyst', name: 'Phân tích mẫu', description: 'Phân tích', role: 'Specialist',
  applied_revision: 0, pending_revision: null };

const CONFIG = {
  ...AGENT, version: 0, instructions: 'Dùng tool để đọc số liệu.', model_ref: 'model-specialist', model_catalog: ['model-specialist'],
  model_labels: {}, delegate_agent_ids: [], tool_ids: ['read_metrics'], tool_catalog: ['read_metrics'],
  skill_ids: [], skill_catalog: ['stock-review', 'ticket-triage'],
  skill_options: [
    { skill_id: 'stock-review', name: 'Rà soát tồn kho', description: 'Dùng khi cần rà soát tồn kho theo kho' },
    { skill_id: 'ticket-triage', name: 'Phân loại phiếu', description: 'Dùng khi phân loại phiếu' },
  ],
};

describe('AgentsView', () => {
  it('chọn skill từ skill_options (tên + mô tả) và lưu skill_ids', async () => {
    const stub = stubFetch((url, init) => {
      if (url.includes('/configuration-revisions') && init?.method === 'POST') {
        const body = JSON.parse(String(init.body));
        return jsonResponse({ ...CONFIG, ...body, revision: 1, version: 1, status: 'applied', created_at: new Date().toISOString() }, 201);
      }
      if (url.includes('/api/v1/agents/stock-analyst/configuration')) return jsonResponse(CONFIG);
      if (url.includes('/api/v1/agents')) return jsonResponse({ items: [AGENT], next_cursor: null });
      return undefined;
    });
    const onSaved = vi.fn();
    render(<AgentsView devUser={MANAGER} onTryAgent={vi.fn()} onSaved={onSaved} />);

    fireEvent.click(await screen.findByRole('button', { name: 'Skill' }, { timeout: 3000 }));
    const skill = screen.getByRole('option', { name: /Rà soát tồn kho/ });
    expect(screen.getByText('Dùng khi cần rà soát tồn kho theo kho')).toBeInTheDocument();
    expect(skill).toHaveAttribute('aria-selected', 'false');
    fireEvent.click(skill);
    expect(within(screen.getByRole('list', { name: 'Skill đã chọn' })).getByText('Rà soát tồn kho')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Lưu và áp dụng' }));

    expect(await screen.findByRole('status')).toHaveTextContent('Đã áp dụng v1');
    const [save] = stub.callsTo('/configuration-revisions');
    expect(save.body).toMatchObject({ skill_ids: ['stock-review'], tool_ids: ['read_metrics'], expected_version: 0 });
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
  });

  it('tool chọn trong tool đã bind của Template, kèm risk tier và connector', async () => {
    const config = { ...CONFIG, tool_ids: [], tool_catalog: ['read_metrics', 'ticket_lookup'], tool_options: [
      { tool_id: 'read_metrics', description: 'Đọc số liệu kho', connector: 'fixture_file', risk_tier: 'R' },
      { tool_id: 'ticket_lookup', description: 'Tra ticket bàn dịch vụ', connector: 'mcp', risk_tier: 'RX' },
    ] };
    const stub = stubFetch((url, init) => {
      if (url.includes('/configuration-revisions') && init?.method === 'POST') {
        const body = JSON.parse(String(init.body));
        return jsonResponse({ ...config, ...body, revision: 1, version: 1, status: 'applied', created_at: new Date().toISOString() }, 201);
      }
      if (url.includes('/api/v1/agents/stock-analyst/configuration')) return jsonResponse(config);
      if (url.includes('/api/v1/agents')) return jsonResponse({ items: [AGENT], next_cursor: null });
      return undefined;
    });
    render(<AgentsView devUser={MANAGER} onTryAgent={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Tools' }, { timeout: 3000 }));
    const tool = screen.getByRole('option', { name: /ticket_lookup/ });
    expect(screen.getByText('Mức rủi ro RX · MCP — Tra ticket bàn dịch vụ')).toBeInTheDocument();
    expect(screen.getByText('Mức rủi ro R — Đọc số liệu kho')).toBeInTheDocument();
    fireEvent.click(tool);
    fireEvent.click(screen.getByRole('option', { name: /read_metrics/ }));
    // Chip hiện risk tier; bỏ chip thì bỏ luôn tool khỏi cấu hình.
    const chips = screen.getByRole('list', { name: 'Tools đã chọn' });
    expect(within(chips).getByText('ticket_lookup · RX').closest('li')).toHaveClass('amber');
    expect(within(chips).getByText('read_metrics · R').closest('li')).toHaveClass('blue');
    fireEvent.click(within(chips).getByRole('button', { name: 'Bỏ read_metrics · R' }));
    expect(within(chips).queryByText('read_metrics · R')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Lưu và áp dụng' }));
    expect(await screen.findByRole('status')).toHaveTextContent('Đã áp dụng v1');
    const [save] = stub.callsTo('/configuration-revisions');
    expect(save.body).toMatchObject({ tool_ids: ['ticket_lookup'] });
  });

  it('403 khi đọc cấu hình: nói rõ thiếu agent.read', async () => {
    stubFetch((url) => url.includes('/configuration') ? errorResponse(403, 'forbidden', 'Không đủ quyền')
      : url.includes('/api/v1/agents') ? jsonResponse({ items: [AGENT], next_cursor: null }) : undefined);
    render(<AgentsView devUser="user-sample-no-role" onTryAgent={vi.fn()} />);
    expect(await screen.findByRole('alert')).toHaveTextContent('cần agent.read');
  });

  it('Spec 014: không có agent.create (403) thì không hiện nút Tạo agent', async () => {
    stubFetch((url) => url.includes('/creation-options') ? errorResponse(403, 'forbidden', 'Không đủ quyền')
      : url.includes('/api/v1/agents/stock-analyst/configuration') ? jsonResponse(CONFIG)
      : url.includes('/api/v1/agents') ? jsonResponse({ items: [AGENT], next_cursor: null }) : undefined);
    render(<AgentsView devUser="user-sample-reviewer-1" onTryAgent={vi.fn()} />);
    await screen.findByRole('form', { name: 'Sửa cấu hình agent' });
    expect(screen.queryByRole('button', { name: 'Tạo agent' })).not.toBeInTheDocument();
  });

  it('Spec 014: form tạo agent chỉ gồm lựa chọn API trả về và gửi đúng body', async () => {
    const options = {
      template_version: 4, supervisor_roles: ['ops-manager'], model_catalog: ['model-specialist'], model_labels: {},
      default_model_ref: 'model-specialist',
      tool_options: [{ tool_id: 'read_metrics', description: 'Đọc số liệu', connector: 'fixture_file', risk_tier: 'R' }],
      corpus_options: [], skill_options: [], effect_options: [],
      delegate_options: [{ agent_id: 'policy-reader', name: 'Đọc quy định', description: 'Quy định kho' }],
      parent_options: [{ agent_id: 'sample-orchestrator', name: 'Điều phối', description: '' }],
    };
    const stub = stubFetch((url, init) => {
      if (url.includes('/creation-options')) return jsonResponse(options);
      if (url.endsWith('/api/v1/agents') && init?.method === 'POST') {
        return jsonResponse({ agent_id: 'kho-moi', template_version: 5, disabled: false, revision: 0 }, 201);
      }
      if (url.includes('/api/v1/agents/stock-analyst/configuration')) return jsonResponse(CONFIG);
      if (url.includes('/api/v1/agents/kho-moi/configuration')) return jsonResponse({ ...CONFIG, agent_id: 'kho-moi' });
      if (url.includes('/api/v1/agents')) return jsonResponse({ items: [AGENT], next_cursor: null });
      return undefined;
    });
    const onSaved = vi.fn();
    render(<AgentsView devUser={MANAGER} onTryAgent={vi.fn()} onSaved={onSaved} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Tạo agent' }));
    const form = screen.getByRole('form', { name: 'Tạo agent mới' });
    fireEvent.change(screen.getByLabelText(/ID agent/), { target: { value: 'kho-moi' } });
    fireEvent.change(screen.getByLabelText('Tên agent'), { target: { value: 'Kho mới' } });
    fireEvent.change(screen.getByLabelText('Chuyên môn'), { target: { value: 'Tra cứu' } });
    fireEvent.change(screen.getByLabelText('Instructions'), { target: { value: 'Chỉ dẫn' } });
    fireEvent.click(screen.getByRole('button', { name: 'Tools' }));
    expect(screen.queryByRole('option', { name: /ticket_lookup/ })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('option', { name: /read_metrics/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Giao việc cho' }));
    fireEvent.click(screen.getByRole('option', { name: /Đọc quy định/ }));
    fireEvent.submit(form);
    expect(await screen.findByRole('status')).toHaveTextContent('Đã tạo agent kho-moi (Template v5).');
    const [created] = stub.calls.filter(call => call.method === 'POST');
    expect(created.body).toMatchObject({ expected_template_version: 4, member_id: 'kho-moi', supervisor_role: 'ops-manager',
      model_ref: 'model-specialist', tools: ['read_metrics'], delegates: ['policy-reader'], reports_to: null });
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
      return undefined;
    });
    render(<AgentsView devUser={MANAGER} onTryAgent={vi.fn()} />);
    expect(await screen.findByText(/Agent đang tắt/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Mở chat thử' })).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: 'Bật lại agent' }));
    expect(await screen.findByRole('status')).toHaveTextContent('Đã bật lại agent (Template v8).');
    const [status] = stub.callsTo('/status');
    expect(status.body).toEqual({ expected_template_version: 7, disabled: false });
  });

  it('demo_configuration_only: báo môi trường không cho sửa cấu hình', async () => {
    stubFetch((url) => url.includes('/api/v1/agents')
      ? errorResponse(403, 'demo_configuration_only', 'Config editor chỉ bật ở local/test/demo') : undefined);
    render(<AgentsView devUser={MANAGER} onTryAgent={vi.fn()} />);
    expect(await screen.findByRole('alert')).toHaveTextContent('chỉ bật ở local/test/demo');
  });
});
