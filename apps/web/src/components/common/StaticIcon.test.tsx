import { render } from '@testing-library/react';
import { Search } from 'lucide';
import { describe, expect, it } from 'vitest';
import { StaticIcon } from './StaticIcon';

describe('StaticIcon', () => {
  it('vẽ các phần tử của icon lucide trong một svg ẩn với trình đọc màn hình', () => {
    const { container } = render(<StaticIcon icon={Search} size={15} className="text-muted" />);
    const svg = container.querySelector('svg')!;
    expect(svg).toHaveAttribute('aria-hidden', 'true');
    expect(svg).toHaveAttribute('width', '15');
    expect(svg).toHaveClass('text-muted');
    expect(svg.querySelector('circle')).toHaveAttribute('r', '8');
    expect(svg.querySelector('path')).toHaveAttribute('d', 'm21 21-4.3-4.3');
  });
});
