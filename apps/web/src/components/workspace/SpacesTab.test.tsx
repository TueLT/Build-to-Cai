import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { renderWithToaster } from '../../test/renderWithToaster';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';
import { announceTemplateVersion } from './templateVersionSync';
import { SpacesTab } from './SpacesTab';

/** Dữ liệu tổng hợp theo contract `/api/v1/admin/spaces` (Spec 087 §6); không phải dữ liệu thật. */
const ADMIN = 'user-sample-admin';

const SPACE = {
  org_id: 'org-sample-lop-a', name: 'Lớp A', status: 'active', template_id: '_sample', version: 1, latest_version: 2,
  template_version: 1, slot_values: { drive_root: 'folder-a' },
  members: [{ principal_id: 'user-sample-director', display_name: 'Giám đốc mẫu', role_ids: ['director'] }],
  disabled_agents: ['sample-reviewer'], request_count: 3, run_count: 5, last_activity_at: null,
};

const VIEW = {
  items: [SPACE],
  templates: [{
    template_id: '_sample', name: 'Template mẫu', latest_version: 2, versions: [1, 2],
    slots: [{ name: 'drive_root', type: 'drive_folder', required: true, description: 'Thư mục gốc' }],
    roles: [{ role_id: 'director', title: 'Giám đốc' }, { role_id: 'reviewer', title: 'Người rà soát' }],
  }],
  people: [
    { principal_id: 'user-sample-director', display_name: 'Giám đốc mẫu', blocked: false },
    { principal_id: 'user-sample-reviewer', display_name: 'Người rà soát mẫu', blocked: false },
    { principal_id: ADMIN, display_name: 'Quản trị mẫu', blocked: true },
  ],
};

function handler(url: string, init?: RequestInit) {
  if (!url.includes('/api/v1/admin/spaces')) return undefined;
  const receipt = { org_id: 'org-sample-lop-b', template_version: 1, digest: 'sha256:x', disabled_agents: [] };
  if (init?.method === 'POST') return jsonResponse(receipt, 201);
  if (init?.method === 'PATCH' || init?.method === 'PUT') return jsonResponse({ ...receipt, org_id: SPACE.org_id, template_version: 2 });
  return jsonResponse(VIEW);
}

afterEach(() => vi.unstubAllGlobals());

describe('SpacesTab', () => {
  it('liệt kê space với version, slot, agent tắt và số đếm; nâng version gửi version mới nhất', async () => {
    const api = stubFetch(handler);
    renderWithToaster(<SpacesTab devUser={ADMIN} />);

    const row = (await screen.findByText('Lớp A')).closest('tr') as HTMLElement;
    expect(within(row).getByText('org-sample-lop-a')).toBeInTheDocument();
    expect(within(row).getByText('drive_root: folder-a')).toBeInTheDocument();
    expect(within(row).getByText('1 agent tắt (thiếu người giám sát)')).toBeInTheDocument();
    expect(within(row).getByText('3 yêu cầu · 5 lượt chạy')).toBeInTheDocument();

    fireEvent.click(within(row).getByRole('button', { name: 'Nâng lên v2' }));
    await screen.findByText('Đã nâng lên v2.');
    const [patch] = api.callsTo('/api/v1/admin/spaces/org-sample-lop-a');
    expect(patch.method).toBe('PATCH');
    expect(patch.body).toEqual({ version: 2, expected_template_version: 1 });
    expect(patch.headers['Idempotency-Key']).toBeTruthy();
  });

  it('form mở space cần tên và slot bắt buộc; người quản lý space không chọn được; gửi người kèm role', async () => {
    const api = stubFetch(handler);
    renderWithToaster(<SpacesTab devUser={ADMIN} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Mở space' }));

    const dialog = await screen.findByRole('dialog');
    const submit = within(dialog).getByRole('button', { name: 'Mở space' });
    expect(submit).toBeDisabled();
    fireEvent.change(within(dialog).getByLabelText('Tên space'), { target: { value: 'Lớp B' } });
    expect(submit).toBeDisabled(); // còn thiếu slot bắt buộc
    fireEvent.change(within(dialog).getByPlaceholderText('Thư mục gốc'), { target: { value: ' folder-b ' } });
    expect(submit).toBeEnabled();

    expect(within(dialog).getByRole('checkbox', { name: 'Quản trị mẫu' })).toBeDisabled();
    expect(within(dialog).getByText('Người quản lý space không vào space')).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('checkbox', { name: 'Người rà soát mẫu' }));
    const roles = within(dialog).getByRole('group', { name: 'Role của Người rà soát mẫu' });
    fireEvent.click(within(roles).getByRole('button', { name: 'Người rà soát' }));

    fireEvent.click(submit);
    await screen.findByText('Đã mở Lớp B.');
    const post = api.calls.find((call) => call.method === 'POST' && call.url.includes('/api/v1/admin/spaces'));
    expect(post?.body).toEqual({
      name: 'Lớp B', template_id: '_sample', slot_values: { drive_root: 'folder-b' },
      members: [{ member_id: 'user-sample-reviewer', role_ids: ['reviewer'] }],
    });
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('sửa người của space thay toàn bộ danh sách với version bản dựng đang thấy', async () => {
    const api = stubFetch(handler);
    renderWithToaster(<SpacesTab devUser={ADMIN} />);
    const row = (await screen.findByText('Lớp A')).closest('tr') as HTMLElement;
    fireEvent.click(within(row).getByRole('button', { name: 'Người' }));

    const dialog = await screen.findByRole('dialog', { name: 'Người của Lớp A' });
    expect(within(dialog).getByRole('checkbox', { name: 'Giám đốc mẫu' })).toBeChecked();
    fireEvent.click(within(dialog).getByRole('checkbox', { name: 'Người rà soát mẫu' }));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lưu' }));

    await screen.findByText('Đã lưu người của Lớp A.');
    const [put] = api.callsTo('/api/v1/admin/spaces/org-sample-lop-a/members');
    expect(put.method).toBe('PUT');
    expect(put.body).toEqual({
      members: [{ member_id: 'user-sample-director', role_ids: ['director'] }, { member_id: 'user-sample-reviewer', role_ids: [] }],
      expected_template_version: 1,
    });
  });

  it('thiếu space.manage: ghi rõ cần quyền; tab Role & quyền lưu version mới thì đọc lại và hiện bảng', async () => {
    let allowed = false;
    stubFetch((url, init) => (url.includes('/api/v1/admin/spaces') && !allowed
      ? errorResponse(403, 'forbidden', 'Không đủ quyền (viewer_denied).') : handler(url, init)));
    renderWithToaster(<SpacesTab devUser={ADMIN} />);
    expect(await screen.findByText(/Cần quyền space.manage/)).toBeInTheDocument();
    allowed = true;
    announceTemplateVersion(3, 'roles');
    expect(await screen.findByText('Lớp A')).toBeInTheDocument();
  });

  it('làm mới corpus của space: báo corpus nào chưa nạp được', async () => {
    const api = stubFetch((url, init) => (url.includes('/corpora/refresh') ? jsonResponse({
      org_id: SPACE.org_id, items: [
        { corpus_id: 'tai-lieu', ok: true, created: true, documents: 4 },
        { corpus_id: 'quy-che', ok: false, created: false, error_code: 'account_not_connected' },
      ],
    }) : handler(url, init)));
    renderWithToaster(<SpacesTab devUser={ADMIN} />);
    const row = (await screen.findByText('Lớp A')).closest('tr') as HTMLElement;
    fireEvent.click(within(row).getByRole('button', { name: 'Làm mới corpus' }));
    expect(await screen.findByText('1/2 corpus của Lớp A chưa nạp được: account_not_connected.')).toBeInTheDocument();
    const [refresh] = api.callsTo('/api/v1/admin/spaces/org-sample-lop-a/corpora/refresh');
    expect(refresh.method).toBe('POST');
  });

  it('trong một space: báo space không mở được space khác', async () => {
    stubFetch(() => errorResponse(403, 'forbidden', 'Không đủ quyền (space_requires_root_org).'));
    renderWithToaster(<SpacesTab devUser="user-sample-director" />);
    expect(await screen.findByText(/Bạn đang ở trong một space/)).toBeInTheDocument();
  });
});
