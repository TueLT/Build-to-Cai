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

  it('nhiều điểm trên thẻ hẹp: chỉ vẽ nhãn trục x cách quãng, bảng số liệu vẫn đủ mọi điểm', () => {
    const labels = Array.from({ length: 31 }, (_, index) => `${index + 1} thg 10`);
    const { container } = render(<AreaChart ariaLabel="Chi phí" xLabels={labels}
      series={[{ key: 'cost', label: 'Chi phí', color: 'var(--chart-1)', values: labels.map(() => 1) }]} />);
    const drawn = [...container.querySelectorAll('svg text')].map((node) => node.textContent).filter((text) => text?.includes('thg'));
    expect(drawn.length).toBeLessThan(10);
    expect(drawn[0]).toBe('1 thg 10');
    expect(within(screen.getByRole('table', { name: 'Chi phí' })).getAllByRole('row')).toHaveLength(32);
  });

  it('màu chuỗi đều là biến theme (không có mã màu cố định không đổi theo chủ đề tối)', () => {
    expect(SERIES_COLORS.every((color) => color.startsWith('var(--'))).toBe(true);
  });
});
