import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ApiErrorBanner } from './ApiStateBanner';
import { ApiError } from '../../api/client';

describe('ApiErrorBanner', () => {
  it('lỗi 5xx không có mã riêng: câu cho người dùng ở vị trí chính, mã HTTP/code chỉ trong "Chi tiết kỹ thuật"', () => {
    render(<ApiErrorBanner error={new ApiError(500, { message: 'Internal Server Error' })} />);
    const alert = screen.getByRole('alert');
    expect(alert.querySelector('strong')).toHaveTextContent('Hệ thống gặp lỗi khi xử lý yêu cầu này');
    const details = alert.querySelector('details')!;
    expect(details).not.toHaveAttribute('open');
    expect(details).toHaveTextContent('Chi tiết kỹ thuật');
    expect(details).toHaveTextContent('HTTP 500');
    expect(alert.querySelector('strong')).not.toHaveTextContent('HTTP');
  });
});
