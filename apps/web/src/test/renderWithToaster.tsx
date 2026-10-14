import React from 'react';
import { render, type RenderOptions } from '@testing-library/react';
import { Toaster } from '../components/common/Toaster';

/**
 * Render kèm `<Toaster />` như ở main.tsx. Kết quả thao tác (đã lưu, không lưu được…) là thông báo đẩy nằm ngoài trang,
 * nên test của màn đó kiểm tra toast thay cho dòng chữ trong trang: `screen.findByText('Đã lưu')`, vùng `region` tên "Thông báo".
 */
export function renderWithToaster(ui: React.ReactElement, options?: RenderOptions) {
  return render(<>{ui}<Toaster /></>, options);
}
