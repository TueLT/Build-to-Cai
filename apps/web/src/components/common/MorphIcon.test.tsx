import { render, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Check, Copy } from 'lucide';
import { MorphIcon as LibraryMorphIcon } from 'morphicons/react';
import { canonicalD } from 'morphicons/dom';
import type { IconInput } from 'morphicons';
import { MorphIcon } from './MorphIcon';

const node = (icon: typeof Check) => icon[2] as unknown as IconInput;

// Spec 140 D16: icon chưa đổi hình vẽ tĩnh (không hook/driver của thư viện), cùng `<svg>` với thư viện.
describe('MorphIcon', () => {
  it('lúc đầu vẽ đúng `<svg>` mà thư viện vẽ', () => {
    const ours = render(<MorphIcon icon={Copy} size={16} className="text-x" label="Sao chép" />);
    const library = render(<LibraryMorphIcon icon={node(Copy)} size={16} className="text-x" label="Sao chép" reducedMotion="user" />);
    expect(ours.container.innerHTML).toBe(library.container.innerHTML);
    expect(ours.container.querySelector('path')?.getAttribute('d')).toBe(canonicalD(node(Copy)));
  });

  it('icon đổi thì chuyển sang icon của thư viện và tới hình mới', async () => {
    const { container, rerender } = render(<MorphIcon icon={Copy} reducedMotion="always" />);
    rerender(<MorphIcon icon={Check} reducedMotion="always" />);
    await waitFor(() => expect(container.querySelector('path')?.getAttribute('d')).toBe(canonicalD(node(Check))));
  });
});
