import { act, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { useVisibleRevision, visibleTimeout } from './pageVisibility';

function setHidden(hidden: boolean) {
  Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => (hidden ? 'hidden' : 'visible') });
  document.dispatchEvent(new Event('visibilitychange'));
}

describe('pageVisibility', () => {
  afterEach(() => { setHidden(false); vi.useRealTimers(); });

  it('useVisibleRevision: đóng băng khi tab ẩn hoặc panel ẩn, hiện lại thì theo revision mới', () => {
    const hook = renderHook(({ revision, active }) => useVisibleRevision(revision, active),
      { initialProps: { revision: 1, active: true } });
    expect(hook.result.current).toBe(1);
    act(() => setHidden(true));
    hook.rerender({ revision: 2, active: true });
    expect(hook.result.current).toBe(1);
    act(() => setHidden(false));
    expect(hook.result.current).toBe(2);
    hook.rerender({ revision: 3, active: false });
    expect(hook.result.current).toBe(2);
    hook.rerender({ revision: 3, active: true });
    expect(hook.result.current).toBe(3);
  });

  it('visibleTimeout: hết hạn lúc tab ẩn thì chờ tới khi hiện lại', () => {
    vi.useFakeTimers();
    const callback = vi.fn();
    setHidden(true);
    visibleTimeout(callback, 100);
    vi.advanceTimersByTime(200);
    expect(callback).not.toHaveBeenCalled();
    setHidden(false);
    expect(callback).toHaveBeenCalledTimes(1);
  });
});
