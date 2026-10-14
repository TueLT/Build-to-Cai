import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../../api/client';
import { TOAST_DURATION_MS, Toaster, clearToasts, toast, toastApiError, toastSuccess, toastWarning } from './Toaster';

describe('Toaster', () => {
  beforeEach(() => { vi.useFakeTimers(); });
  afterEach(() => { act(() => clearToasts()); vi.useRealTimers(); });

  it('hiện ở vùng thông báo, tự ẩn sau 5 giây', () => {
    render(<Toaster />);
    act(() => { toast('Đã lưu.', { severity: 'success' }); });
    expect(screen.getByRole('region', { name: 'Thông báo trạng thái' })).toHaveTextContent('Đã lưu.');
    act(() => { vi.advanceTimersByTime(TOAST_DURATION_MS - 100); });
    expect(screen.getByText('Đã lưu.')).toBeInTheDocument();
    act(() => { vi.advanceTimersByTime(200); }); // hết 5 giây → bắt đầu ẩn
    act(() => { vi.advanceTimersByTime(200); }); // xong hiệu ứng ẩn
    expect(screen.queryByText('Đã lưu.')).not.toBeInTheDocument();
  });

  it('rê chuột vào thì tạm dừng đếm; bấm Đóng thì ẩn ngay; lỗi dùng role="alert"', () => {
    render(<Toaster />);
    act(() => { toast('Không lưu được.', { severity: 'error' }); });
    const alert = screen.getByRole('alert');
    fireEvent.mouseEnter(alert.parentElement!);
    act(() => { vi.advanceTimersByTime(TOAST_DURATION_MS * 2); });
    expect(screen.getByRole('alert')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Đóng' }));
    act(() => { vi.advanceTimersByTime(200); });
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('toastApiError: toast đỏ với mô tả lỗi + mã lỗi; lỗi thường dùng fallback', () => {
    render(<Toaster />);
    act(() => { toastApiError(new ApiError(500, { message: 'Hỏng rồi', code: 'internal_error' })); });
    expect(screen.getByRole('alert')).toHaveTextContent('Hỏng rồi');
    expect(screen.getByRole('alert')).toHaveTextContent('internal_error');
    act(() => { toastApiError(new Error('x'), 'Không lưu được.'); });
    expect(screen.getAllByRole('alert')[1]).toHaveTextContent('Không lưu được.');
  });

  it('toastSuccess / toastWarning đặt đúng mức màu', () => {
    render(<Toaster />);
    act(() => { toastSuccess('Đã lưu.'); toastWarning('Không đổi.'); });
    expect(screen.getByText('Đã lưu.').closest('[data-severity]')).toHaveAttribute('data-severity', 'success');
    expect(screen.getByText('Không đổi.').closest('[data-severity]')).toHaveAttribute('data-severity', 'warning');
  });
});
