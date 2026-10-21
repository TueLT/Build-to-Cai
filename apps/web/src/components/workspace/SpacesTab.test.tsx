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

  it('Spec 093: ô Tài liệu hiện số corpus sẵn sàng, đang nạp, hoặc số chưa nạp kèm gợi ý; làm mới xong thì đọc lại', async () => {
    const corpus = (id: string, extra: object) => ({ corpus_id: id, description: id, documents: null, last_error: null, attempted: true, ...extra });
    const ready = (id: string) => corpus(id, { status: 'ready', documents: 2 });
    const failed = (id: string, at: string, code: string) => corpus(id, { status: 'pending', last_error: { code, hint: 'Gợi ý của server', at } });
    const items = [
      { ...SPACE, corpora: [ready('a'), ready('b'), ready('c'), ready('d'),
        failed('e', '2026-10-20T01:00:00Z', 'empty'), failed('f', '2026-10-20T02:00:00Z', 'google_reauth_required'),
        failed('g', '2026-10-20T00:00:00Z', 'not_found')] },
      { ...SPACE, org_id: 'org-sample-lop-b', name: 'Lớp B', corpora: [ready('a')] },
      { ...SPACE, org_id: 'org-sample-lop-c', name: 'Lớp C', corpora: [corpus('a', { status: 'pending', attempted: false })] },
      { ...SPACE, org_id: 'org-sample-lop-d', name: 'Lớp D', corpora: [] },
    ];
    const api = stubFetch((url, init) => {
      if (url.includes('/corpora/refresh')) return jsonResponse({ org_id: SPACE.org_id, items: [{ corpus_id: 'e', ok: true, created: true, documents: 1 }] });
      if (url.includes('/api/v1/admin/spaces') && (init?.method ?? 'GET') === 'GET') return jsonResponse({ ...VIEW, items });
      return handler(url, init);
    });
    renderWithToaster(<SpacesTab devUser={ADMIN} />);
    expect(await screen.findByRole('columnheader', { name: 'Tài liệu' })).toBeInTheDocument();
    const rowOf = (name: string) => screen.getByText(name).closest('tr') as HTMLElement;
    const a = await screen.findByLabelText('Tài liệu của Lớp A: 4/7 corpus sẵn sàng');
    expect(a).toHaveTextContent('4/7 sẵn sàng · 3 chưa nạp');
    // Lỗi gần nhất quyết định gợi ý, theo câu của FE cho mã đã biết.
    expect(a).toHaveTextContent('Kết nối Google của tổ chức hết hạn: kết nối lại ở trang Kết nối, tài liệu tự nạp sau đó.');
    expect(within(rowOf('Lớp B')).getByText('1/1 sẵn sàng')).toBeInTheDocument();
    expect(within(rowOf('Lớp C')).getByText('Đang nạp…')).toBeInTheDocument();
    expect(within(rowOf('Lớp D')).getByText('—')).toBeInTheDocument();

    const before = api.callsTo('/api/v1/admin/spaces').filter((call) => !call.method || call.method === 'GET').length;
    fireEvent.click(within(rowOf('Lớp A')).getByRole('button', { name: 'Làm mới corpus' }));
    await screen.findByText('Đã làm mới 1/1 corpus của Lớp A.');
    await waitFor(() => expect(api.callsTo('/api/v1/admin/spaces')
      .filter((call) => !call.method || call.method === 'GET').length).toBeGreaterThan(before));
  });

  it('Spec 161: nhập space → Template mới vào danh sách → form Mở space điền sẵn tên, slot và người có trong tổ chức', async () => {
    let imported = false;
    const withImport = {
      ...VIEW, templates: [...VIEW.templates, {
        template_id: 'lop-hoc', name: 'Lớp học', latest_version: 1, versions: [1],
        slots: [{ name: 'kho', type: 'drive_folder', required: true, description: 'Kho tài liệu' }],
        roles: [{ role_id: 'reviewer', title: 'Người rà soát' }],
      }],
    };
    const space = {
      name: 'Lớp nhập', slot_values: { kho: 'folder-x' }, members: [
        { principal_id: 'user-sample-reviewer', display_name: 'Người rà soát mẫu', role_ids: ['reviewer', 'gone'], match: 'ok' },
        { principal_id: 'user-elsewhere', display_name: 'Người ngoài', role_ids: ['reviewer'], match: 'not_in_org' },
      ],
    };
    stubFetch((url, init) => {
      if (url.endsWith('/admin/template-config/import/preview')) {
        return jsonResponse({ bundle_digest: 'd1', kind: 'space', template_id: 'lop-hoc', source_template_id: 'lop-hoc', name: 'Lớp học',
          description: '', mode: 'new', current_version: null, next_version: 1, summary: null, files: [], issues: [],
          needs_connector_manage: false, space });
      }
      if (url.endsWith('/admin/template-config/import')) {
        imported = true;
        return jsonResponse({ template_id: 'lop-hoc', name: 'Lớp học', version: 1, created: true, digest: 'x', space });
      }
      if (url.includes('/api/v1/admin/spaces') && (init?.method ?? 'GET') === 'GET') return jsonResponse(imported ? withImport : VIEW);
      return handler(url, init);
    });
    renderWithToaster(<SpacesTab devUser={ADMIN} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Nhập space' }));
    const dialog = await screen.findByRole('dialog', { name: 'Nhập space' });
    fireEvent.change(within(dialog).getByLabelText('Chọn file .zip hoặc kéo thả vào đây'),
      { target: { files: [new File(['PK'], 'lop.zip', { type: 'application/zip' })] } });
    expect(await within(dialog).findByText('Tên: Lớp nhập')).toBeInTheDocument();
    expect(within(dialog).getByText(/không có trong tổ chức, bỏ qua/)).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Nhập thành v1' }));

    const open = await screen.findByRole('dialog', { name: 'Mở space mới' });
    expect(within(open).getByLabelText('Tên space')).toHaveValue('Lớp nhập');
    expect(within(open).getByPlaceholderText('Kho tài liệu')).toHaveValue('folder-x');
    expect(within(open).getByRole('checkbox', { name: 'Người rà soát mẫu' })).toBeChecked();
    expect(within(open).getByRole('button', { name: 'Người rà soát' })).toHaveAttribute('aria-pressed', 'true');
    expect(within(open).getByRole('button', { name: 'Mở space' })).toBeEnabled();
  });

  it('Spec 162: "Mở space" ở thư viện mở sẵn form với Template + version đó', async () => {
    stubFetch(handler);
    renderWithToaster(<SpacesTab devUser={ADMIN} openFor={{ template_id: '_sample', version: 1 }} />);
    const dialog = await screen.findByRole('dialog', { name: 'Mở space mới' });
    expect(within(dialog).getByLabelText('Tên space')).toHaveValue('');
    expect(within(dialog).getByPlaceholderText('Thư mục gốc')).toHaveValue('');
    expect(within(dialog).getByRole('button', { name: 'Mở space' })).toBeDisabled();
  });

  it('Spec 161: xuất space mở hộp chọn kèm slot/người', async () => {
    stubFetch(handler);
    renderWithToaster(<SpacesTab devUser={ADMIN} />);
    const row = (await screen.findByText('Lớp A')).closest('tr') as HTMLElement;
    fireEvent.click(within(row).getByRole('button', { name: 'Xuất' }));
    const dialog = await screen.findByRole('dialog', { name: 'Xuất space Lớp A' });
    expect(within(dialog).getByRole('checkbox', { name: 'Kèm giá trị slot (id thư mục, file Drive…)' })).not.toBeChecked();
    expect(within(dialog).getByRole('checkbox', { name: 'Kèm người (id, tên, vai trò; không có email)' })).not.toBeChecked();
  });

  it('trong một space: báo space không mở được space khác', async () => {
    stubFetch(() => errorResponse(403, 'forbidden', 'Không đủ quyền (space_requires_root_org).'));
    renderWithToaster(<SpacesTab devUser="user-sample-director" />);
    expect(await screen.findByText(/Bạn đang ở trong một space/)).toBeInTheDocument();
  });
});
