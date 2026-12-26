import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, onTestFinished, vi } from 'vitest';
import { LoginView } from './LoginView';
import { DEV_PERSONAS } from '../../api/identities';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';

/** `GET /auth/config` (Spec 057 §1) theo từng kịch bản; route khác không được gọi. */
function stubConfig(config: { google_enabled: boolean; dev_identity_enabled: boolean } | 'missing') {
  return stubFetch((url) => {
    if (!url.endsWith('/api/v1/auth/config')) return undefined;
    return config === 'missing' ? errorResponse(404, 'not_found', 'chưa có route') : jsonResponse(config);
  });
}

describe('LoginView', () => {
  it('mở link trải nghiệm, chọn người mẫu và vào mà không nhập mã', async () => {
    window.history.replaceState({}, '', '/login?next=%2Fworkspace#demo=shared-demo-link');
    const principalId = 'user-shared-demo-manager';
    onTestFinished(() => { delete DEV_PERSONAS[principalId]; });
    let accessGranted = false;
    const stub = stubFetch((url, init) => {
      if (url.endsWith('/api/v1/auth/config')) {
        return jsonResponse({ google_enabled: false, dev_identity_enabled: true, preview_access_required: !accessGranted });
      }
      if (url === '/api/preview-access' && init?.method === 'POST') {
        expect(init.body).toEqual(new URLSearchParams({ code: 'shared-demo-link' }));
        accessGranted = true;
        return new Response(null, { status: 204 });
      }
      if (url.endsWith('/api/v1/auth/dev-personas') && accessGranted) {
        return jsonResponse({ items: [{ org_id: 'org-demo', org_name: 'Demo', people: [
          { principal_id: principalId, display_name: 'Quản lý đội xe', roles: [] },
        ] }] });
      }
      return undefined;
    });
    const onSuccess = vi.fn();
    render(<LoginView onSuccess={onSuccess} />);
    const enter = await screen.findByRole('button', { name: 'Vào bằng người mẫu' });
    expect(screen.getByRole('heading', { name: 'Đăng nhập' })).toBeInTheDocument();
    expect(screen.queryByLabelText('Mã truy cập demo')).not.toBeInTheDocument();
    expect(window.location.hash).toBe('');
    expect(window.location.search).toBe('?next=%2Fworkspace');

    fireEvent.click(screen.getByRole('button', { name: 'Chọn người dùng mẫu' }));
    fireEvent.click(await screen.findByRole('option', { name: /Quản lý đội xe/ }));
    fireEvent.click(enter);
    expect(onSuccess).toHaveBeenCalledWith(principalId);
    expect(stub.calls.map((call) => call.url)).toEqual([
      '/api/preview-access', '/api/v1/auth/config', '/api/v1/auth/dev-personas',
    ]);
  });

  it('không tải người mẫu khi chưa có link trải nghiệm hợp lệ', async () => {
    const stub = stubFetch((url) => {
      if (url.endsWith('/api/v1/auth/config')) {
        return jsonResponse({ google_enabled: false, dev_identity_enabled: true, preview_access_required: true });
      }
      return undefined;
    });
    render(<LoginView onSuccess={vi.fn()} />);
    expect(await screen.findByRole('status')).toHaveTextContent('Mở link trải nghiệm');
    expect(screen.queryByRole('button', { name: 'Vào bằng người mẫu' })).not.toBeInTheDocument();
    expect(stub.callsTo('/auth/dev-personas')).toHaveLength(0);
  });

  it('liệt kê người mẫu của people file theo org, gồm tài khoản không role; Google tắt thì không có nút Google', async () => {
    const stub = stubConfig({ google_enabled: false, dev_identity_enabled: true });
    render(<LoginView onSuccess={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Chọn người dùng mẫu' }));
    const options = within(screen.getByRole('listbox')).getAllByRole('option');
    const ids = options.map((option) => option.getAttribute('data-value')!);
    expect(options.map((option) => option.textContent)).toEqual(ids.map((id) =>
      `${DEV_PERSONAS[id].initials}${DEV_PERSONAS[id].full}`));
    // Xếp theo org: org trống org-new (Spec 089, Spec 178), rồi org của Template fixture test (chỉ có ở Vitest/E2E).
    const orgOrder = [...new Set(ids.map((id) => DEV_PERSONAS[id].org))];
    expect(orgOrder).toEqual(['org-new', 'org-sample', 'org-sample-b', 'org-sample-debate', 'org-sample-sandbox', 'org-sample-files',
      'org-sample-computer']);
    for (const id of ['user-sample-no-role', 'user-b-no-role', 'user-b-tech-1', 'user-debate-owner', 'user-files-owner', 'user-new-admin']) {
      expect(ids).toContain(id);
    }
    expect(screen.queryByText(/Google/)).not.toBeInTheDocument();
    // Hỏi config rồi người mẫu từ DB (backend trong test chưa có route → 404, dùng danh sách chép tay); không gửi danh tính.
    expect(stub.calls.map((call) => call.url)).toEqual(['/api/v1/auth/config', '/api/v1/auth/dev-personas']);
    expect(stub.calls.every((call) => call.headers['X-Dev-User'] === undefined)).toBe(true);
  });

  it('người mẫu lấy từ DB: mỗi org một nhóm có tiêu đề tên ngắn của Template, dòng phụ là role; người mới thêm vào Template hiện ngay', async () => {
    stubFetch((url) => {
      if (url.endsWith('/api/v1/auth/config')) return jsonResponse({ google_enabled: false, dev_identity_enabled: true });
      if (!url.endsWith('/api/v1/auth/dev-personas')) return undefined;
      return jsonResponse({ items: [
        { org_id: 'org-ops', org_name: 'ACME Fleet Intelligence', template_name: 'ACME Fleet Intelligence',
          people: [{ principal_id: 'user-ops-manager', display_name: 'Quản lý vận hành', roles: ['Quản lý vận hành'] }] },
        { org_id: 'org-new', org_name: 'Tổ chức mới', template_name: 'Trường CS101',
          people: [
            { principal_id: 'user-new-admin', display_name: 'Quản trị tổ chức mới', roles: ['Quản trị org'] },
            { principal_id: 'user-gv-01', display_name: 'Cô Lan', roles: ['Giảng viên'] },
            { principal_id: 'user-sv-01', display_name: 'Minh', roles: [] },
          ] },
      ] });
    });
    const onSuccess = vi.fn();
    render(<LoginView onSuccess={onSuccess} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Chọn người dùng mẫu' }));
    // Menu có thể hiện danh sách dự phòng trước khi request người mẫu từ DB hoàn tất.
    const options = await waitFor(() => {
      const loaded = within(screen.getByRole('listbox')).getAllByRole('option');
      expect(loaded.map((option) => option.getAttribute('data-value'))).toEqual([
        'user-ops-manager', 'user-new-admin', 'user-gv-01', 'user-sv-01']);
      return loaded;
    });
    const byId = (id: string) => options.find((option) => option.getAttribute('data-value') === id)!;
    const headers = within(screen.getByRole('listbox')).getAllByRole('presentation').map((row) => row.textContent);
    expect(headers).toEqual(['ACMEF', 'Trường CS101']);
    // Role trùng tên tài khoản không lặp lại.
    expect(byId('user-ops-manager').textContent).toBe('QHQuản lý vận hành');
    expect(byId('user-gv-01')).toHaveTextContent('Giảng viên');
    expect(byId('user-sv-01')).toHaveTextContent('Chưa có role');
    fireEvent.click(byId('user-gv-01'));
    fireEvent.click(screen.getByRole('button', { name: 'Vào bằng người mẫu' }));
    expect(onSuccess).toHaveBeenCalledWith('user-gv-01');
    // Đăng nhập bằng tên cũng nhận người lấy từ DB.
    expect(DEV_PERSONAS['user-gv-01']).toMatchObject({ name: 'Cô Lan', org: 'org-new' });
  });

  it('vào bằng người mẫu đã chọn (kể cả không role)', async () => {
    stubConfig({ google_enabled: false, dev_identity_enabled: true });
    const onSuccess = vi.fn();
    render(<LoginView onSuccess={onSuccess} />);
    const enter = await screen.findByRole('button', { name: 'Vào bằng người mẫu' });
    expect(enter).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: 'Chọn người dùng mẫu' }));
    fireEvent.click(screen.getAllByRole('option').find((option) => option.getAttribute('data-value') === 'user-sample-no-role')!);
    fireEvent.click(enter);
    expect(onSuccess).toHaveBeenCalledWith('user-sample-no-role');
  });

  it('không có ô tên đăng nhập và mật khẩu: chỉ Google và người mẫu', async () => {
    stubConfig({ google_enabled: true, dev_identity_enabled: true });
    render(<LoginView onSuccess={vi.fn()} />);
    await screen.findByRole('button', { name: 'Chọn người dùng mẫu' });
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Mật khẩu')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Đăng nhập' })).not.toBeInTheDocument();
  });

  it('Google bật: nút "Đăng nhập bằng Google" trỏ tới /auth/google/start kèm next, người mẫu nằm dưới vạch chia', async () => {
    stubConfig({ google_enabled: true, dev_identity_enabled: true });
    render(<LoginView onSuccess={vi.fn()} next="/tasks?tab=mine" />);
    const google = await screen.findByRole('link', { name: 'Đăng nhập bằng Google' });
    expect(google).toHaveAttribute('href', `/api/v1/auth/google/start?${new URLSearchParams({ next: '/tasks?tab=mine' })}`);
    expect(google.querySelector('svg')).not.toBeNull();
    expect(screen.getByText('hoặc dùng tài khoản mẫu')).toBeInTheDocument();
    // Nút Google đứng trên bộ chọn người mẫu.
    const sample = screen.getByRole('button', { name: 'Chọn người dùng mẫu' });
    expect(google.compareDocumentPosition(sample) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('quản trị viên trong bộ chọn ở trang đăng nhập dùng cùng nút vào bằng người mẫu', async () => {
    stubFetch((url) => {
      if (url.endsWith('/api/v1/auth/config')) return jsonResponse({ google_enabled: false, dev_identity_enabled: true });
      if (!url.endsWith('/api/v1/auth/dev-personas')) return undefined;
      return jsonResponse({ items: [{ org_id: 'org-demo', org_name: 'Demo', people: [
        { principal_id: 'user-demo-admin', display_name: 'Quản trị demo', roles: ['Quản trị tổ chức'] },
        { principal_id: 'user-demo-operator', display_name: 'Vận hành demo', roles: [] },
      ] }] });
    });
    const onSuccess = vi.fn();
    render(<LoginView onSuccess={onSuccess} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Chọn người dùng mẫu' }));
    const admin = await screen.findByRole('option', { name: /Quản trị demo/ });
    expect(admin).toHaveTextContent('Quản trị tổ chức');
    fireEvent.click(admin);
    fireEvent.click(screen.getByRole('button', { name: 'Vào bằng người mẫu' }));
    expect(onSuccess).toHaveBeenCalledWith('user-demo-admin');
  });

  it('dev identity tắt (production): chỉ còn nút Google, không có bộ chọn người mẫu', async () => {
    stubConfig({ google_enabled: true, dev_identity_enabled: false });
    render(<LoginView onSuccess={vi.fn()} />);
    expect(await screen.findByRole('link', { name: 'Đăng nhập bằng Google' }))
      .toHaveAttribute('href', '/api/v1/auth/google/start?next=%2Fworkspace');
    expect(screen.queryByRole('button', { name: 'Chọn người dùng mẫu' })).not.toBeInTheDocument();
    expect(screen.queryByText('hoặc dùng tài khoản mẫu')).not.toBeInTheDocument();
  });

  it('?error=google_not_linked: báo tài khoản Google chưa được cấp quyền', async () => {
    window.history.pushState({}, '', '/login?error=google_not_linked');
    stubConfig({ google_enabled: true, dev_identity_enabled: true });
    render(<LoginView onSuccess={vi.fn()} />);
    expect(await screen.findByTestId('signin-error')).toHaveTextContent(
      'Tài khoản Google này chưa được cấp quyền vào cAI. Nhờ quản trị viên thêm email của bạn ở trang Thành viên.');
  });

  it('Google đã tắt thì ẩn lỗi Google từ URL đăng nhập cũ', async () => {
    window.history.pushState({}, '', '/login?error=google_not_linked');
    stubConfig({ google_enabled: false, dev_identity_enabled: true });
    render(<LoginView onSuccess={vi.fn()} />);
    await screen.findByRole('button', { name: 'Chọn người dùng mẫu' });
    expect(screen.queryByTestId('signin-error')).not.toBeInTheDocument();
  });

  it('?error=signup_expired: màn tạo tổ chức hết hạn (Spec 098), đăng nhập Google lại', async () => {
    window.history.pushState({}, '', '/login?error=signup_expired');
    stubConfig({ google_enabled: true, dev_identity_enabled: false });
    render(<LoginView onSuccess={vi.fn()} />);
    expect(await screen.findByTestId('signin-error')).toHaveTextContent('Phiên tạo tổ chức đã hết hạn');
  });

  it('?error=rate_limited: quá nhiều lần đăng nhập từ một mạng (Spec 112 §7)', async () => {
    window.history.pushState({}, '', '/login?error=rate_limited');
    stubConfig({ google_enabled: true, dev_identity_enabled: false });
    render(<LoginView onSuccess={vi.fn()} />);
    expect(await screen.findByTestId('signin-error')).toHaveTextContent(
      'Có quá nhiều lần đăng nhập từ mạng này. Đợi khoảng 10 phút rồi thử lại.');
  });

  it('backend chưa có /auth/config: giữ luồng người mẫu, ẩn nút Google', async () => {
    stubConfig('missing');
    render(<LoginView onSuccess={vi.fn()} />);
    expect(await screen.findByRole('button', { name: 'Chọn người dùng mẫu' })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Đăng nhập bằng Google' })).not.toBeInTheDocument();
  });
});
