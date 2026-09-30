import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { LoginView } from './LoginView';

describe('LoginView', () => {
  it('liệt kê người mẫu của people file theo org, gồm tài khoản không role; không có nút Google', () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch');
    render(<LoginView onSuccess={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Chọn người dùng mẫu' }));
    const options = within(screen.getByRole('listbox')).getAllByRole('option').map((option) => option.textContent ?? '');
    // Xếp theo org: org xuất hiện theo đúng thứ tự người mẫu trong people file.
    const orgOrder = [...new Set(options.map((text) => text.match(/(org-[\w-]+) · /)?.[1]))];
    expect(orgOrder).toEqual(['org-sample', 'org-sample-b', 'org-sample-debate', 'org-sample-sandbox', 'org-sample-files', 'org-green-sm']);
    for (const id of ['user-sample-no-role', 'user-b-no-role', 'user-b-tech-1', 'user-debate-owner', 'user-files-owner', 'user-fleet-manager']) {
      expect(options.some((text) => text.endsWith(` · ${id}`))).toBe(true);
    }
    expect(screen.queryByText(/Google/)).not.toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it('vào bằng người mẫu đã chọn (kể cả không role)', () => {
    const onSuccess = vi.fn();
    render(<LoginView onSuccess={onSuccess} />);
    const enter = screen.getByRole('button', { name: 'Vào bằng người mẫu' });
    expect(enter).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: 'Chọn người dùng mẫu' }));
    fireEvent.click(screen.getByRole('option', { name: /· user-sample-no-role$/ }));
    fireEvent.click(enter);
    expect(onSuccess).toHaveBeenCalledWith('user-sample-no-role');
  });

  it('đăng nhập bằng tên: chỉ nhận ID người mẫu', () => {
    const onSuccess = vi.fn();
    render(<LoginView onSuccess={onSuccess} />);
    fireEvent.change(screen.getByLabelText('Tên đăng nhập'), { target: { value: 'nguoi-la' } });
    fireEvent.change(screen.getByLabelText('Mật khẩu'), { target: { value: 'matkhau' } });
    fireEvent.click(screen.getByRole('button', { name: 'Đăng nhập' }));
    expect(screen.getByRole('alert')).toHaveTextContent('không đúng');
    expect(onSuccess).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText('Tên đăng nhập'), { target: { value: ' user-b-desk-head ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Đăng nhập' }));
    expect(onSuccess).toHaveBeenCalledWith('user-b-desk-head');
  });
});
