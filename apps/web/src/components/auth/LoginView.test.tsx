import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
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
  it('liệt kê người mẫu của people file theo org, gồm tài khoản không role; Google tắt thì không có nút Google', async () => {
    const stub = stubConfig({ google_enabled: false, dev_identity_enabled: true });
    render(<LoginView onSuccess={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Chọn người dùng mẫu' }));
    const options = within(screen.getByRole('listbox')).getAllByRole('option');
    const ids = options.map((option) => option.getAttribute('data-value')!);
    expect(options.map((option) => option.textContent)).toEqual(ids.map((id) =>
      `${DEV_PERSONAS[id].initials}${DEV_PERSONAS[id].full}`));
    // Xếp theo org: org-green-sm (sản phẩm), org trống org-new (Spec 089), rồi org của Template fixture test (chỉ có ở Vitest/E2E).
    const orgOrder = [...new Set(ids.map((id) => DEV_PERSONAS[id].org))];
    expect(orgOrder).toEqual(['org-green-sm', 'org-new', 'org-sample', 'org-sample-b', 'org-sample-debate', 'org-sample-sandbox', 'org-sample-files']);
    for (const id of ['user-sample-no-role', 'user-b-no-role', 'user-b-tech-1', 'user-debate-owner', 'user-files-owner', 'user-fleet-manager', 'user-new-admin']) {
      expect(ids).toContain(id);
    }
    expect(screen.queryByText(/Google/)).not.toBeInTheDocument();
    // Chỉ hỏi config; không gửi danh tính.
    expect(stub.calls.map((call) => call.url)).toEqual(['/api/v1/auth/config']);
    expect(stub.calls[0].headers['X-Dev-User']).toBeUndefined();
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

  it('đăng nhập bằng tên: chỉ nhận ID người mẫu', async () => {
    stubConfig({ google_enabled: false, dev_identity_enabled: true });
    const onSuccess = vi.fn();
    render(<LoginView onSuccess={onSuccess} />);
    fireEvent.change(await screen.findByLabelText('Tên đăng nhập'), { target: { value: 'nguoi-la' } });
    fireEvent.change(screen.getByLabelText('Mật khẩu'), { target: { value: 'matkhau' } });
    fireEvent.click(screen.getByRole('button', { name: 'Đăng nhập' }));
    expect(screen.getByRole('alert')).toHaveTextContent('không đúng');
    expect(onSuccess).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText('Tên đăng nhập'), { target: { value: ' user-b-desk-head ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Đăng nhập' }));
    expect(onSuccess).toHaveBeenCalledWith('user-b-desk-head');
  });

  it('Google bật: nút "Đăng nhập bằng Google" trỏ tới /auth/google/start kèm next, người mẫu nằm dưới vạch chia', async () => {
    stubConfig({ google_enabled: true, dev_identity_enabled: true });
    render(<LoginView onSuccess={vi.fn()} next="/tasks?tab=mine" />);
    const google = await screen.findByRole('link', { name: 'Đăng nhập bằng Google' });
    expect(google).toHaveAttribute('href', `/api/v1/auth/google/start?${new URLSearchParams({ next: '/tasks?tab=mine' })}`);
    expect(google.querySelector('svg')).not.toBeNull();
    expect(screen.getByText('hoặc dùng tài khoản mẫu')).toBeInTheDocument();
    expect(screen.getByLabelText('Tên đăng nhập')).toBeInTheDocument();
    // Nút Google đứng trên bộ chọn người mẫu.
    const sample = screen.getByRole('button', { name: 'Chọn người dùng mẫu' });
    expect(google.compareDocumentPosition(sample) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('dev identity tắt (production): chỉ còn nút Google, không có form/bộ chọn người mẫu', async () => {
    stubConfig({ google_enabled: true, dev_identity_enabled: false });
    render(<LoginView onSuccess={vi.fn()} />);
    expect(await screen.findByRole('link', { name: 'Đăng nhập bằng Google' }))
      .toHaveAttribute('href', '/api/v1/auth/google/start?next=%2Fworkspace');
    expect(screen.queryByLabelText('Tên đăng nhập')).not.toBeInTheDocument();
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

  it('?error=signup_expired: màn tạo tổ chức hết hạn (Spec 098), đăng nhập Google lại', async () => {
    window.history.pushState({}, '', '/login?error=signup_expired');
    stubConfig({ google_enabled: true, dev_identity_enabled: false });
    render(<LoginView onSuccess={vi.fn()} />);
    expect(await screen.findByTestId('signin-error')).toHaveTextContent('Phiên tạo tổ chức đã hết hạn');
  });

  it('backend chưa có /auth/config: giữ luồng người mẫu, ẩn nút Google', async () => {
    stubConfig('missing');
    render(<LoginView onSuccess={vi.fn()} />);
    expect(await screen.findByLabelText('Tên đăng nhập')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Đăng nhập bằng Google' })).not.toBeInTheDocument();
  });
});
