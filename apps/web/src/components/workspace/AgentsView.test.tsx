import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { AgentsView } from './AgentsView';
import { MANAGER } from '../../test/fixtures';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';

const AGENT = { agent_id: 'stock-analyst', name: 'Phân tích mẫu', description: 'Phân tích', role: 'Specialist',
  delegation_role: 'specialist', applied_revision: 0, pending_revision: null };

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

    const skill = await screen.findByRole('checkbox', { name: /Rà soát tồn kho/ });
    expect(screen.getByText('Dùng khi cần rà soát tồn kho theo kho')).toBeInTheDocument();
    expect(skill).not.toBeChecked();
    fireEvent.click(skill);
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
    const tool = await screen.findByRole('checkbox', { name: /ticket_lookup/ });
    expect(screen.getByText('Mức rủi ro RX · MCP — Tra ticket bàn dịch vụ')).toBeInTheDocument();
    expect(screen.getByText('Mức rủi ro R — Đọc số liệu kho')).toBeInTheDocument();
    fireEvent.click(tool);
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

  it('demo_configuration_only: báo môi trường không cho sửa cấu hình', async () => {
    stubFetch((url) => url.includes('/api/v1/agents')
      ? errorResponse(403, 'demo_configuration_only', 'Config editor chỉ bật ở local/test/demo') : undefined);
    render(<AgentsView devUser={MANAGER} onTryAgent={vi.fn()} />);
    expect(await screen.findByRole('alert')).toHaveTextContent('chỉ bật ở local/test/demo');
  });
});
