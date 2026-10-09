import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { MascotColorPicker } from './MascotColorPicker';

describe('MascotColorPicker', () => {
  it('mặc định chọn Tự động; bấm ô màu thì báo màu đó, bấm Tự động thì báo null', () => {
    const onChange = vi.fn();
    render(<MascotColorPicker value={null} onChange={onChange} autoColor="blue" />);
    expect(screen.getByRole('radio', { name: 'Tự động' })).toBeChecked();
    expect(screen.getAllByRole('radio')).toHaveLength(13);
    fireEvent.click(screen.getByRole('radio', { name: 'Cam' }));
    expect(onChange).toHaveBeenLastCalledWith('orange');
    fireEvent.click(screen.getByRole('radio', { name: 'Tự động' }));
    expect(onChange).toHaveBeenLastCalledWith(null);
  });

  it('đánh dấu màu đang chọn và đổi bằng phím mũi tên', () => {
    const onChange = vi.fn();
    render(<MascotColorPicker value="red" onChange={onChange} autoColor="blue" />);
    const red = screen.getByRole('radio', { name: 'Đỏ' });
    expect(red).toBeChecked();
    fireEvent.keyDown(red, { key: 'ArrowRight' });
    expect(onChange).toHaveBeenLastCalledWith('blue');
    fireEvent.keyDown(red, { key: 'ArrowLeft' });
    expect(onChange).toHaveBeenLastCalledWith(null);
  });

  it('khóa màu đã có agent khác dùng, nêu tên agent, nhưng vẫn cho chọn màu của chính mình', () => {
    const onChange = vi.fn();
    const taken = new Map([['red', 'A01 Quản lý'], ['blue', 'A02 Tình trạng']] as const);
    render(<MascotColorPicker value="blue" onChange={onChange} autoColor="green" taken={taken} />);
    const red = screen.getByRole('radio', { name: 'Đỏ — đã dùng cho A01 Quản lý' });
    expect(red).toBeDisabled();
    fireEvent.click(red);
    expect(onChange).not.toHaveBeenCalled();
    expect(screen.getByRole('radio', { name: 'Xanh lam' })).toBeEnabled();
    expect(screen.getByRole('radio', { name: 'Cam' })).toBeEnabled();
    // Mũi tên bỏ qua ô bị khóa: từ Tự động sang phải là Đỏ (khóa) → nhảy tới Xanh lam (màu của mình).
    fireEvent.keyDown(screen.getByRole('radio', { name: 'Tự động' }), { key: 'ArrowRight' });
    expect(onChange).toHaveBeenLastCalledWith('blue');
  });
});
