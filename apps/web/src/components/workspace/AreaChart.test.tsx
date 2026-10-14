import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { AreaChart, SERIES_COLORS } from './AreaChart';

describe('AreaChart', () => {
  it('có bảng số liệu cho trình đọc màn hình (giá trị, chỗ trống là —) bên cạnh hình vẽ', () => {
    render(<AreaChart ariaLabel="Số trace" xLabels={['6/10', '7/10', '8/10']}
      series={[{ key: 'ok', label: 'Thành công', color: 'var(--green)', values: [1, null, 3] }]} />);
    expect(screen.getByRole('img', { name: 'Số trace' })).toBeInTheDocument();
    const table = screen.getByRole('table', { name: 'Số trace' });
    expect(within(table).getByRole('columnheader', { name: 'Thành công' })).toBeInTheDocument();
    expect(within(within(table).getByRole('row', { name: /6\/10/ })).getByRole('cell')).toHaveTextContent('1');
    expect(within(within(table).getByRole('row', { name: /7\/10/ })).getByRole('cell')).toHaveTextContent('—');
  });

  it('bảng số liệu ẩn nằm trong khung `sr-only` có gốc định vị `relative`: không kéo dài vùng cuộn của cả trang', () => {
    const { container } = render(<AreaChart ariaLabel="Số trace" xLabels={['6/10', '7/10']}
      series={[{ key: 'ok', label: 'Thành công', color: 'var(--green)', values: [1, 2] }]} />);
    const root = container.firstElementChild as HTMLElement;
    expect(root).toHaveClass('relative');
    const table = within(root).getByRole('table', { name: 'Số trace' });
    // Phần tử `sr-only` là div (cắt được nội dung); `table` tự nó không co nhỏ hơn nội dung nên không được là phần tử `sr-only`.
    expect(table.parentElement).toHaveClass('sr-only');
    expect(table).not.toHaveClass('sr-only');
  });

  it('màu chuỗi đều là biến theme (không có mã màu cố định không đổi theo chủ đề tối)', () => {
    expect(SERIES_COLORS.every((color) => color.startsWith('var(--'))).toBe(true);
  });
});
