import { render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { MyChangeRequests, sentNotice } from './MyChangeRequests';
import { jsonResponse, stubFetch } from '../../test/apiStub';

/** Dữ liệu tổng hợp theo contract `/api/v1/template-changes` (Spec 058 §12); không phải dữ liệu thật. */
const ME = 'user-fleet-manager';
const T0 = '2026-10-06T08:00:00Z';
const ADMIN = { principal_id: 'user-fleet-admin', display_name: 'Quản trị org Green SM' };

function change(id: string, overrides: Record<string, unknown> = {}) {
  return {
    proposal_id: id, revision: 1, expected_version: 0, run_id: `run_${id}`, status: 'pending', title: `Sửa cấu hình agent ${id}`,
    summary: 'Agent chạy quá lâu', operation: 'agent.configure', target: 'gsm-tinh-trang-xe', body: {}, base_template_version: 2,
    gate_action: 'agent.configure', requester_id: ME, requester_name: 'Quản lý phụ trách đội xe', created_at: T0, expires_at: T0,
    updated_at: T0, decision: null, result: null, can_decide: false, approvers: [ADMIN],
    changes: [{ field: 'reasoning_effort', before: null, after: 'high' }], ...overrides,
  };
}

describe('sentNotice', () => {
  const t = (key: string, options?: Record<string, unknown>) => `${key}|${JSON.stringify(options ?? {})}`;
  it('nêu rõ ai duyệt khi có người giữ quyền; không có thì dùng câu chung', () => {
    expect(sentNotice(t, { approvers: [ADMIN] })).toContain('Quản trị org Green SM (user-fleet-admin)');
    expect(sentNotice(t, { approvers: [] })).toBe('agents.requestSent|{}');
    expect(sentNotice(t, undefined)).toBe('agents.requestSent|{}');
  });
});

describe('MyChangeRequests', () => {
  it('hiện yêu cầu của chính mình với trạng thái: chờ ai duyệt, đã áp, bị từ chối kèm ghi chú, áp thất bại', async () => {
    stubFetch((url) => url.includes('/api/v1/template-changes') ? jsonResponse({ can_propose: true, items: [
      change('tcr_wait'),
      change('tcr_ok', { status: 'applied', result: { template_version: 7, code: null, message: null },
        decision: { actor_id: 'user-fleet-admin', choice: 'approve', comment: null, created_at: T0 } }),
      change('tcr_no', { status: 'rejected', decision: { actor_id: 'user-fleet-admin', choice: 'reject', comment: 'Chưa đủ lý do', created_at: T0 } }),
      change('tcr_bad', { status: 'failed', result: { template_version: null, code: 'template_changed', message: 'Template đã thay đổi' },
        decision: { actor_id: 'user-fleet-admin', choice: 'approve', comment: null, created_at: T0 } }),
      change('tcr_other', { requester_id: 'user-someone-else' }),
    ] }) : undefined);
    render(<MyChangeRequests devUser={ME} reloadKey={0} />);
    const section = await screen.findByRole('region', { name: 'Yêu cầu của tôi' });
    // Chỉ yêu cầu của mình (admin xem cả org vẫn không thấy yêu cầu người khác ở đây).
    expect(within(section).getAllByRole('listitem')).toHaveLength(4);
    const item = (title: string) => within(within(section).getByText(title).closest('li') as HTMLElement);
    expect(item('Sửa cấu hình agent tcr_wait').getByText(/Đang chờ Quản trị org Green SM duyệt/)).toBeInTheDocument();
    expect(item('Sửa cấu hình agent tcr_wait').getByText('Chờ duyệt')).toBeInTheDocument();
    expect(item('Sửa cấu hình agent tcr_ok').getByText(/Đã duyệt và áp dụng \(Template v7\)/)).toBeInTheDocument();
    expect(item('Sửa cấu hình agent tcr_no').getByText(/Bị user-fleet-admin từ chối/)).toBeInTheDocument();
    expect(item('Sửa cấu hình agent tcr_no').getByText(/Chưa đủ lý do/)).toBeInTheDocument();
    // Kết quả nổi bật theo trạng thái (được duyệt / bị từ chối / lỗi / đang chờ), không chỉ một huy hiệu nhỏ.
    const status = (title: string) => (within(section).getByText(title).closest('li') as HTMLElement).dataset.status;
    expect([status('Sửa cấu hình agent tcr_wait'), status('Sửa cấu hình agent tcr_ok'),
      status('Sửa cấu hình agent tcr_no'), status('Sửa cấu hình agent tcr_bad')]).toEqual(['pending', 'applied', 'rejected', 'failed']);
    expect(within(section).getByText('Sửa cấu hình agent tcr_ok').closest('li')).toHaveClass('border-l-[var(--green)]');
    expect(within(section).getByText('Sửa cấu hình agent tcr_no').closest('li')).toHaveClass('border-l-[var(--red)]');
    expect(item('Sửa cấu hình agent tcr_bad').getByText(/áp thất bại: Template đã thay đổi/)).toBeInTheDocument();
  });

  it('không có yêu cầu nào của mình thì nói cách gửi, không liệt kê yêu cầu của người khác', async () => {
    stubFetch((url) => url.includes('/api/v1/template-changes') ? jsonResponse({ can_propose: true, items: [change('tcr_x', { requester_id: 'other' })] }) : undefined);
    render(<MyChangeRequests devUser={ME} reloadKey={0} />);
    const section = await screen.findByRole('region', { name: 'Yêu cầu của tôi' });
    expect(section).toHaveTextContent(/Bạn chưa gửi yêu cầu nào/);
    expect(within(section).queryByRole('listitem')).not.toBeInTheDocument();
  });
});
