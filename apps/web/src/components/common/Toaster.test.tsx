import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { TOAST_DURATION_MS, Toaster, clearToasts, toast } from './Toaster';

describe('Toaster', () => {
  beforeEach(() => { vi.useFakeTimers(); });
  afterEach(() => { act(() => clearToasts()); vi.useRealTimers(); });

  it('hiện ở vùng thông báo, tự ẩn sau 5 giây', () => {
    render(<Toaster />);
    act(() => { toast('Đã lưu.', { severity: 'success' }); });
    expect(screen.getByRole('region', { name: 'Thông báo' })).toHaveTextContent('Đã lưu.');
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
});
