import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { LoginView } from './LoginView';

/** Mật khẩu bất kỳ đủ 6 ký tự; màn này không đối chiếu mật khẩu nên không có credential thật. */
const MAT_KHAU_DU_DAI = 'abcdef';

function renderLogin() {
  const onSuccess = vi.fn();
  render(<LoginView onSuccess={onSuccess} />);
  return { onSuccess };
}

function submitForm(username: string, password: string) {
  fireEvent.change(screen.getByLabelText('Tên đăng nhập'), { target: { value: username } });
  fireEvent.change(screen.getByLabelText('Mật khẩu'), { target: { value: password } });
  fireEvent.click(screen.getByRole('button', { name: 'Đăng nhập' }));
}

describe('LoginView', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it('hiển thị đủ thành phần của màn đăng nhập', () => {
    renderLogin();
    expect(screen.getByLabelText('Tên đăng nhập')).toBeVisible();
    expect(screen.getByLabelText('Mật khẩu')).toBeVisible();
    expect(screen.getByRole('button', { name: 'Hiện mật khẩu' })).toBeVisible();
    expect(screen.getByRole('button', { name: 'Đăng nhập' })).toBeVisible();
    expect(screen.getByRole('button', { name: 'Đăng nhập với Google' })).toBeVisible();
    expect(screen.getByRole('note')).toHaveTextContent('Đăng nhập mô phỏng');
  });

  it('báo lỗi khi tên đăng nhập để trống', () => {
    const { onSuccess } = renderLogin();
    submitForm('   ', MAT_KHAU_DU_DAI);
    expect(screen.getByRole('alert')).toHaveTextContent('Vui lòng nhập tên đăng nhập');
    expect(onSuccess).not.toHaveBeenCalled();
    const usernameInput = screen.getByLabelText('Tên đăng nhập');
    expect(usernameInput).toHaveAttribute('aria-invalid', 'true');
    expect(usernameInput).toHaveFocus();
  });

  it.each(['user-van-hanh', 'user-nhan-luc'])('chọn demo %s mà không cần nhập form', principalId => {
    const { onSuccess } = renderLogin();
    const enterDemo = screen.getByRole('button', { name: 'Vào bằng tài khoản demo' });
    expect(enterDemo).toBeDisabled();
    fireEvent.click(enterDemo);
    expect(onSuccess).not.toHaveBeenCalled();

    fireEvent.change(screen.getByRole('combobox', { name: 'Chọn tài khoản demo để test' }), {
      target: { value: principalId },
    });
    fireEvent.click(enterDemo);

    expect(onSuccess).toHaveBeenCalledExactlyOnceWith(principalId);
    expect(screen.getByLabelText('Tên đăng nhập')).toHaveValue('');
    expect(screen.getByLabelText('Mật khẩu')).toHaveValue('');
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('báo lỗi khi mật khẩu ngắn hơn 6 ký tự', () => {
    const { onSuccess } = renderLogin();
    submitForm('user-van-hanh', 'abc');
    expect(screen.getByRole('alert')).toHaveTextContent('Mật khẩu tối thiểu 6 ký tự');
    expect(onSuccess).not.toHaveBeenCalled();
    expect(screen.getByLabelText('Mật khẩu')).toHaveFocus();
  });

  it('báo lỗi khi tên đăng nhập không thuộc danh tính demo', () => {
    const { onSuccess } = renderLogin();
    submitForm('khong-ton-tai', MAT_KHAU_DU_DAI);
    expect(screen.getByRole('alert')).toHaveTextContent('Tên đăng nhập hoặc mật khẩu không đúng');
    expect(onSuccess).not.toHaveBeenCalled();
    const usernameInput = screen.getByLabelText('Tên đăng nhập');
    expect(usernameInput).toHaveAttribute('aria-invalid', 'true');
    expect(usernameInput).toHaveFocus();
  });

  it('đăng nhập thành công với danh tính demo hợp lệ', () => {
    const { onSuccess } = renderLogin();
    submitForm('  user-nhan-luc  ', MAT_KHAU_DU_DAI);
    expect(onSuccess).toHaveBeenCalledWith('user-nhan-luc');
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('nút Google đăng nhập bằng danh tính mặc định và không gọi mạng', () => {
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    const { onSuccess } = renderLogin();

    fireEvent.click(screen.getByRole('button', { name: 'Đăng nhập với Google' }));

    expect(onSuccess).toHaveBeenCalledWith('user-van-hanh');
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('nút hiện mật khẩu đổi type của ô nhập', () => {
    renderLogin();
    const password = screen.getByLabelText('Mật khẩu');
    expect(password).toHaveAttribute('type', 'password');

    fireEvent.click(screen.getByRole('button', { name: 'Hiện mật khẩu' }));
    expect(password).toHaveAttribute('type', 'text');

    fireEvent.click(screen.getByRole('button', { name: 'Ẩn mật khẩu' }));
    expect(password).toHaveAttribute('type', 'password');
  });

  it('đánh dấu aria-invalid đúng ô đang lỗi', () => {
    renderLogin();
    submitForm('user-van-hanh', 'abc');
    expect(screen.getByLabelText('Mật khẩu')).toHaveAttribute('aria-invalid', 'true');
    expect(screen.getByLabelText('Tên đăng nhập')).not.toHaveAttribute('aria-invalid', 'true');
  });
});
