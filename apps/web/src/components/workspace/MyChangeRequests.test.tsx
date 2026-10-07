import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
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
  beforeEach(() => {
    window.localStorage.removeItem('cai:my-requests:collapsed');
    window.localStorage.removeItem(`cai:my-requests:seen:${ME}`);
  });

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
    // Yêu cầu đã áp chỉ một dòng; bấm tiêu đề mới mở chi tiết.
    expect(item('Sửa cấu hình agent tcr_ok').queryByText(/Đã duyệt và áp dụng/)).not.toBeInTheDocument();
    fireEvent.click(within(section).getByText('Sửa cấu hình agent tcr_ok'));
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

  it('không có yêu cầu nào của mình thì không hiện mục', async () => {
    const stub = stubFetch((url) => url.includes('/api/v1/template-changes') ? jsonResponse({ can_propose: true, items: [change('tcr_x', { requester_id: 'other' })] }) : undefined);
    render(<MyChangeRequests devUser={ME} reloadKey={0} />);
    await waitFor(() => expect(stub.callsTo('/api/v1/template-changes')).toHaveLength(1));
    expect(screen.queryByRole('region', { name: 'Yêu cầu của tôi' })).not.toBeInTheDocument();
  });

  it('thu gọn cả khối, mặc định gọn khi không còn yêu cầu đang chờ và nhớ lựa chọn', async () => {
    stubFetch((url) => url.includes('/api/v1/template-changes') ? jsonResponse({ can_propose: true, items: [
      change('tcr_ok', { status: 'applied', result: { template_version: 7, code: null, message: null } }),
    ] }) : undefined);
    render(<MyChangeRequests devUser={ME} reloadKey={0} />);
    const toggle = await screen.findByRole('button', { name: 'Mở danh sách yêu cầu' });
    expect(screen.queryByRole('listitem')).not.toBeInTheDocument();
    fireEvent.click(toggle);
    expect(screen.getAllByRole('listitem')).toHaveLength(1);
    expect(window.localStorage.getItem('cai:my-requests:collapsed')).toBe('0');
    fireEvent.click(screen.getByRole('button', { name: 'Thu gọn danh sách yêu cầu' }));
    expect(screen.queryByRole('listitem')).not.toBeInTheDocument();
  });

  it('ẩn yêu cầu đã xử lý khỏi danh sách, xem lại và bỏ ẩn; yêu cầu đang chờ không có nút ẩn', async () => {
    let dismissed = false;
    const stub = stubFetch((url, init) => {
      if (url.includes('/dismissal')) { dismissed = init?.method === 'PUT'; return new Response(null, { status: 204 }); }
      return url.includes('/api/v1/template-changes') ? jsonResponse({ can_propose: true, items: [
        change('tcr_wait'), change('tcr_no', { status: 'rejected', dismissed }),
      ] }) : undefined;
    });
    render(<MyChangeRequests devUser={ME} reloadKey={0} />);
    const wait = (await screen.findByText('Sửa cấu hình agent tcr_wait')).closest('li') as HTMLElement;
    expect(within(wait).queryByRole('button', { name: 'Ẩn' })).not.toBeInTheDocument();
    fireEvent.click(within(screen.getByText('Sửa cấu hình agent tcr_no').closest('li') as HTMLElement).getByRole('button', { name: 'Ẩn' }));
    await waitFor(() => expect(screen.queryByText('Sửa cấu hình agent tcr_no')).not.toBeInTheDocument());
    expect(stub.callsTo('/template-changes/tcr_no/dismissal')).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: 'Hiện 1 yêu cầu đã ẩn' }));
    const back = (await screen.findByText('Sửa cấu hình agent tcr_no')).closest('li') as HTMLElement;
    fireEvent.click(within(back).getByRole('button', { name: 'Bỏ ẩn' }));
    await waitFor(() => expect(screen.queryByRole('button', { name: /yêu cầu đã ẩn/ })).not.toBeInTheDocument());
  });

  it('hiện chấm đỏ khi có kết quả mới sau lần xem cuối và tắt khi mở khối', async () => {
    window.localStorage.setItem(`cai:my-requests:seen:${ME}`, '2026-10-06T07:00:00Z');
    stubFetch((url) => url.includes('/api/v1/template-changes') ? jsonResponse({ can_propose: true, items: [
      change('tcr_no', { status: 'rejected', updated_at: '2026-10-06T09:00:00Z' }),
    ] }) : undefined);
    render(<MyChangeRequests devUser={ME} reloadKey={0} />);
    expect(await screen.findByTestId('my-requests-new')).toHaveTextContent('1');
    fireEvent.click(screen.getByRole('button', { name: /danh sách yêu cầu/ }));
    await waitFor(() => expect(screen.queryByTestId('my-requests-new')).not.toBeInTheDocument());
  });
});
