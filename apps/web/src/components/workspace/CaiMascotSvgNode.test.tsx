import { act, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { MASCOT_ANIMS } from '../../lib/caiMascotSprite';
import { CaiMascotSvgNode } from './CaiMascotSvgNode';

describe('CaiMascotSvgNode', () => {
  afterEach(() => { vi.useRealTimers(); });

  it('đổi sang animation ít frame hơn giữa chừng thì về frame 0, không đọc frame không có', () => {
    vi.useFakeTimers();
    const idleFrames = MASCOT_ANIMS.idle.frames.length;
    expect(idleFrames).toBeGreaterThan(MASCOT_ANIMS.walk.frames.length);
    const { container, rerender } = render(<svg><CaiMascotSvgNode anim="idle" /></svg>);
    // Tới frame cuối của idle (vượt số frame của walk).
    act(() => { vi.advanceTimersByTime(((idleFrames - 1) * 1000) / MASCOT_ANIMS.idle.fps + 1); });
    expect(() => rerender(<svg><CaiMascotSvgNode anim="walk" /></svg>)).not.toThrow();
    expect(container.querySelector('g')).not.toBeNull();
  });
});
