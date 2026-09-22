import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { AgentsView } from './AgentsView';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';

const view = { agent_id: 'a1', name: 'Agent thử', description: '', role: 'Tester', instructions: 'Original',
  model_ref: 'm1', skill_ids: [], tool_ids: [], delegation_role: 'coordinator', delegate_agent_ids: [],
  model_catalog: ['m1','m2'], skill_catalog: [], tool_catalog: ['read_metrics'],
  applied_revision: 0, pending_revision: null, version: 0 };

describe('Config agent lưu trực tiếp', () => {
  it('lưu config mới, không approval, mở chat với agent thực', async () => {
    let current = { ...view }; const onTry = vi.fn();
    const api = stubFetch((url, init) => {
      if (url.endsWith('/agents')) return jsonResponse({ items: [current], next_cursor: null });
      if (url.endsWith('/configuration')) return jsonResponse(current);
      if (url.endsWith('/configuration-revisions')) {
        const body = JSON.parse(String(init?.body));
        current = { ...current, ...body, version: 1, applied_revision: 1 };
        return jsonResponse({ ...current, revision: 1, status: 'applied', created_at: '2026-09-21T00:00:00Z' }, 201);
      }
    });
    render(<AgentsView devUser="tester" onTryAgent={onTry} />);
    fireEvent.change(await screen.findByLabelText('Instructions'), { target: { value: 'New instructions' } });
    fireEvent.change(screen.getByLabelText('Model'), { target: { value: 'm2' } });
    expect(screen.getByRole('button', { name: 'Mở chat thử' })).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: 'Lưu và áp dụng' }));
    expect(await screen.findByRole('status')).toHaveTextContent('Đã áp dụng v1');
    expect(api.callsTo('/configuration-revisions')[0].body).toMatchObject({ instructions: 'New instructions', model_ref: 'm2', expected_version: 0 });
    expect(api.calls.some(c => c.url.includes('approval') || c.url.endsWith('/apply'))).toBe(false);
    fireEvent.click(screen.getByRole('button', { name: 'Mở chat thử' }));
    expect(onTry).toHaveBeenCalledWith('a1');
  });

  it('xung đột giữ nội dung đang sửa, tải lại lấy version mới', async () => {
    let conflicted = false;
    stubFetch(url => {
      if (url.endsWith('/agents')) return jsonResponse({ items: [view], next_cursor: null });
      if (url.endsWith('/configuration')) return jsonResponse(conflicted ? { ...view, instructions: 'Other tester', version: 1 } : view);
      if (url.endsWith('/configuration-revisions')) { conflicted = true; return errorResponse(409, 'conflict', 'Cấu hình đã đổi'); }
    });
    render(<AgentsView devUser="tester" onTryAgent={vi.fn()} />);
    fireEvent.change(await screen.findByLabelText('Instructions'), { target: { value: 'My change' } });
    fireEvent.click(screen.getByRole('button', { name: 'Lưu và áp dụng' }));
    await screen.findByText('Cấu hình đã đổi');
    expect(screen.getByLabelText('Instructions')).toHaveValue('My change');
    fireEvent.click(screen.getByRole('button', { name: 'Tải lại' }));
    await waitFor(() => expect(screen.getByLabelText('Instructions')).toHaveValue('Other tester'));
  });

  it('catalog trống hiển thị trung thực; deny không trả form config', async () => {
    stubFetch(url => url.endsWith('/agents') ? jsonResponse({ items: [view], next_cursor: null }) : errorResponse(403, 'forbidden', 'No access'));
    render(<AgentsView devUser="tester" onTryAgent={vi.fn()} />);
    await screen.findByText('No access');
    expect(screen.queryByLabelText('Instructions')).not.toBeInTheDocument();
  });
});
