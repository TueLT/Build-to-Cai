import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { InlineAlert } from './InlineAlert';

describe('InlineAlert', () => {
  it('thông báo tĩnh không có live region, không có nút đóng khi không truyền onClose', () => {
    render(<InlineAlert severity="warning">Sắp hết hạn</InlineAlert>);
    expect(screen.getByText('Sắp hết hạn')).toBeInTheDocument();
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it('chèn động: live="status" / "alert"; có hành động cuối dòng và nút đóng', () => {
    const onClose = vi.fn();
    const { rerender } = render(
      <InlineAlert severity="success" live="status" action={<button type="button">Xem</button>} onClose={onClose}>Đã lưu.</InlineAlert>,
    );
    expect(screen.getByRole('status')).toHaveTextContent('Đã lưu.');
    expect(screen.getByRole('button', { name: 'Xem' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Đóng' }));
    expect(onClose).toHaveBeenCalled();
    rerender(<InlineAlert severity="error" live="alert">Không lưu được.</InlineAlert>);
    expect(screen.getByRole('alert')).toHaveTextContent('Không lưu được.');
  });
});
