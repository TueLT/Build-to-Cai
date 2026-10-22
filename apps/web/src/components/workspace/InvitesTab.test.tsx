import { fireEvent, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { renderWithToaster } from '../../test/renderWithToaster';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';
import { InvitesTab } from './InvitesTab';

/** Dữ liệu tổng hợp theo contract `/api/v1/admin/invites` (Spec 114); không phải dữ liệu thật. */
const ADMIN = 'user-sample-admin';

const INVITE = {
  invite_id: 'inv_0123456789abcdef0123456789abcdef', kind: 'email', email: 'an@example.test', role_ids: ['reviewer'],
  space_org_id: null, space_name: null, space_role_ids: [], locale: 'vi', status: 'pending', created_by: ADMIN,
  created_by_name: 'Quản trị mẫu', created_at: '2026-10-22T05:00:00Z', expires_at: '2026-10-29T05:00:00Z',
  accepted_at: null, accepted_member_id: null, accepted_member_name: null, email_sent: true,
};

const PAGE = {
  items: [
    INVITE,
    { ...INVITE, invite_id: 'inv_1123456789abcdef0123456789abcdef', kind: 'link', email: null, status: 'accepted',
      space_org_id: 'org-sample-lop-a', space_name: 'Lớp A', accepted_at: '2026-10-22T06:00:00Z',
      accepted_member_id: 'user-binh', accepted_member_name: 'Trần Bình' },
  ],
  options: {
    roles: [{ role_id: 'reviewer', title: 'Người rà soát', manages_spaces: false },
      { role_id: 'ops-manager', title: 'Quản lý vận hành', manages_spaces: true }],
    spaces: [{ org_id: 'org-sample-lop-a', name: 'Lớp A', roles: [{ role_id: 'editor', title: 'Biên tập viên', manages_spaces: false }] }],
  },
  pending_limit: 50,
};

afterEach(() => vi.unstubAllGlobals());

describe('InvitesTab', () => {
  it('liệt kê lời mời đang chờ và đã nhận; tạo link mời vào space (không gửi role quản lý space), link hiện một lần', async () => {
    const api = stubFetch((url, init) => {
      if (!url.includes('/api/v1/admin/invites')) return undefined;
      if (init?.method === 'POST') {
        return jsonResponse({ invite: { ...INVITE, kind: 'link', email: null }, accept_path: '/invite#tok_abcdefghijklmnopqrstuvwxyz0123456789ABCD' }, 201);
      }
      return jsonResponse(PAGE);
    });
    renderWithToaster(<InvitesTab devUser={ADMIN} />);

    const pending = await screen.findByRole('region', { name: 'Lời mời đang chờ' });
    expect(within(pending).getByText('an@example.test')).toBeInTheDocument();
    expect(within(screen.getByRole('region', { name: 'Gần đây (30 ngày)' })).getByTestId('invite-recent'))
      .toHaveTextContent(/Trần Bình đã nhận lời mời lúc .* · Lớp A/);

    fireEvent.click(screen.getByRole('button', { name: 'Mời người' }));
    const dialog = await screen.findByRole('dialog', { name: 'Mời người vào tổ chức' });
    fireEvent.click(within(dialog).getByRole('radio', { name: 'Bằng link' }));
    fireEvent.change(within(dialog).getByLabelText('Vào space'), { target: { value: 'org-sample-lop-a' } });
    expect(within(dialog).getByRole('checkbox', { name: 'Quản lý vận hành' })).toBeDisabled();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Tạo link mời' }));
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('Chọn ít nhất một role trong space.');
    fireEvent.click(within(dialog).getByRole('checkbox', { name: 'Biên tập viên' }));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Tạo link mời' }));

    const created = await screen.findByRole('dialog', { name: 'Đã tạo lời mời' });
    expect(within(created).getByLabelText('Link mời')).toHaveValue(
      `${window.location.origin}/invite#tok_abcdefghijklmnopqrstuvwxyz0123456789ABCD`);
    const [post] = api.callsTo('/api/v1/admin/invites').filter((call) => call.method === 'POST');
    expect(post.body).toEqual({ role_ids: [], space_org_id: 'org-sample-lop-a', space_role_ids: ['editor'] });
    expect(post.headers['Idempotency-Key']).toBeTruthy();
  });

  it('không có role.manage, hoặc đang ở trong một space: ghi rõ lý do thay cho băng lỗi', async () => {
    stubFetch((url) => (url.includes('/api/v1/admin/invites')
      ? errorResponse(403, 'forbidden', 'Không đủ quyền') : undefined));
    const { unmount } = renderWithToaster(<InvitesTab devUser={ADMIN} />);
    expect(await screen.findByText('Cần quyền quản lý role (role.manage) để mời người.')).toBeInTheDocument();
    unmount();

    stubFetch((url) => (url.includes('/api/v1/admin/invites')
      ? errorResponse(409, 'template_managed_by_parent', 'org cha quản lý') : undefined));
    renderWithToaster(<InvitesTab devUser="user-space-admin" />);
    expect(await screen.findByText('Lời mời gửi từ tổ chức gốc: space không tự mời người.')).toBeInTheDocument();
  });
});
