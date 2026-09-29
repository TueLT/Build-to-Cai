import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { LoginView } from './LoginView';

describe('LoginView', () => {
  it('liệt kê người mẫu của people file theo org, gồm tài khoản không role; không có nút Google', () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch');
    render(<LoginView onSuccess={vi.fn()} />);
    const select = screen.getByRole('combobox', { name: 'Chọn người mẫu để test' });
    const groups = within(select).getAllByRole('group');
    expect(groups.map((group) => group.getAttribute('label'))).toEqual(['org-sample', 'org-sample-b', 'org-sample-debate', 'org-sample-sandbox', 'org-sample-files', 'org-green-sm']);
    const values = within(select).getAllByRole('option').map((option) => (option as HTMLOptionElement).value);
    expect(values).toContain('user-sample-no-role');
    expect(values).toContain('user-b-no-role');
    expect(values).toContain('user-b-tech-1');
    expect(values).toContain('user-debate-owner');
    expect(values).toContain('user-fleet-manager');
    expect(screen.queryByText(/Google/)).not.toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it('vào bằng người mẫu đã chọn (kể cả không role)', () => {
    const onSuccess = vi.fn();
    render(<LoginView onSuccess={onSuccess} />);
    const enter = screen.getByRole('button', { name: 'Vào bằng người mẫu' });
    expect(enter).toBeDisabled();
    fireEvent.change(screen.getByRole('combobox', { name: 'Chọn người mẫu để test' }), { target: { value: 'user-sample-no-role' } });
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
