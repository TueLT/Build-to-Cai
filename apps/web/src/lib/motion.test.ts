import { afterEach, describe, expect, it, vi } from 'vitest';
import { subscribeSpriteTicks } from './motion';

describe('subscribeSpriteTicks (Spec 140 D16)', () => {
  afterEach(() => { vi.useRealTimers(); });

  it('một timer chung cho mỗi fps, mỗi nhịp gọi mọi người nghe; hết người nghe thì dừng', () => {
    vi.useFakeTimers();
    const a = vi.fn();
    const b = vi.fn();
    const stopA = subscribeSpriteTicks(10, a);
    const stopB = subscribeSpriteTicks(10, b);
    expect(vi.getTimerCount()).toBe(1);
    vi.advanceTimersByTime(300);
    expect(a).toHaveBeenCalledTimes(3);
    expect(b).toHaveBeenCalledTimes(3);
    stopA();
    vi.advanceTimersByTime(100);
    expect(a).toHaveBeenCalledTimes(3);
    expect(b).toHaveBeenCalledTimes(4);
    stopB();
    expect(vi.getTimerCount()).toBe(0);
  });

  it('tab ẩn thì bỏ nhịp', () => {
    vi.useFakeTimers();
    const tick = vi.fn();
    const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(true);
    const stop = subscribeSpriteTicks(6, tick);
    vi.advanceTimersByTime(1000);
    expect(tick).not.toHaveBeenCalled();
    hidden.mockReturnValue(false);
    vi.advanceTimersByTime(1000);
    expect(tick).toHaveBeenCalledTimes(6);
    stop();
    hidden.mockRestore();
  });
});
