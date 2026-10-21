import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ApiErrorBanner } from './ApiStateBanner';
import { ApiError } from '../../api/client';

describe('ApiErrorBanner', () => {
  it('lỗi 5xx không có mã riêng: câu cho người dùng ở vị trí chính, mã HTTP/code chỉ trong "Chi tiết kỹ thuật"', () => {
    render(<ApiErrorBanner error={new ApiError(500, { message: 'Internal Server Error' })} />);
    const alert = screen.getByRole('alert');
    expect(alert.querySelector('strong')).toHaveTextContent('cAI gặp lỗi khi xử lý việc này');
    const details = alert.querySelector('details')!;
    expect(details).not.toHaveAttribute('open');
    expect(details).toHaveTextContent('Chi tiết kỹ thuật');
    expect(details).toHaveTextContent('HTTP 500');
    expect(alert.querySelector('strong')).not.toHaveTextContent('HTTP');
  });

  it('ER-1: có mã yêu cầu thì sao chép được bằng một nút; onDismiss thì có nút đóng', async () => {
    const writeText = vi.fn(() => Promise.resolve());
    Object.assign(navigator, { clipboard: { writeText } });
    const onDismiss = vi.fn();
    render(<ApiErrorBanner error={new ApiError(403, { code: 'forbidden', message: 'x', correlation_id: 'req-123' })}
      onDismiss={onDismiss} />);
    expect(screen.getByRole('alert').querySelector('strong')).toHaveTextContent('Bạn chưa có quyền làm việc này');
    fireEvent.click(screen.getByRole('button', { name: 'Sao chép mã yêu cầu' }));
    expect(writeText).toHaveBeenCalledWith('req-123');
    expect(await screen.findByText('Đã sao chép')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Đóng thông báo lỗi' }));
    expect(onDismiss).toHaveBeenCalled();
  });
});
