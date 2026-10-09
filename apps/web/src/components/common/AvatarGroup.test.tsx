import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { AvatarGroup, type AvatarGroupItem } from './AvatarGroup';

const person = (id: string, src?: string): AvatarGroupItem => ({
  key: id, label: `Người ${id}`, src, fallback: <span data-testid={`fallback-${id}`}>{id.toUpperCase()}</span>,
});

describe('AvatarGroup', () => {
  it('đủ chỗ thì hiện hết, không có "+N", giữ thứ tự và xếp tầng cố định (đứng trước nằm trên)', () => {
    render(<AvatarGroup items={[person('a'), person('b'), person('c')]} max={4} />);
    const items = screen.getAllByTestId('avatar-group-item');
    expect(items).toHaveLength(3);
    expect(items.map((item) => item.textContent)).toEqual(['A', 'B', 'C']);
    expect(items.map((item) => item.style.zIndex)).toEqual(['3', '2', '1']);
    expect(screen.queryByTestId('avatar-group-overflow')).toBeNull();
  });

  it('quá max thì hiện max-1 avatar và "+N" cho phần ẩn', () => {
    render(<AvatarGroup items={['a', 'b', 'c', 'd', 'e', 'f'].map((id) => person(id))} max={4} />);
    expect(screen.getAllByTestId('avatar-group-item').map((item) => item.textContent)).toEqual(['A', 'B', 'C']);
    expect(screen.getByTestId('avatar-group-overflow')).toHaveTextContent('+3');
  });

  it('đúng bằng max thì không cần "+N"', () => {
    render(<AvatarGroup items={['a', 'b', 'c', 'd'].map((id) => person(id))} max={4} />);
    expect(screen.getAllByTestId('avatar-group-item')).toHaveLength(4);
    expect(screen.queryByTestId('avatar-group-overflow')).toBeNull();
  });

  it('có ảnh thì hiện ảnh; ảnh lỗi thì rơi về chữ cái dự phòng', () => {
    render(<AvatarGroup items={[person('a', 'http://x/a.png')]} />);
    const img = screen.getByAltText('Người a');
    expect(screen.queryByTestId('fallback-a')).toBeNull();
    fireEvent.error(img);
    expect(screen.getByTestId('fallback-a')).toBeInTheDocument();
    expect(screen.queryByAltText('Người a')).toBeNull();
  });
});
