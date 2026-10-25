import { act, renderHook, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { useScrollEdges } from './scrollEdges';

/** jsdom không có bố cục: khai số đo cuộn của phần tử để thử mép mờ. */
function setMetrics(element: HTMLElement, metrics: { scrollHeight: number; clientHeight: number; scrollTop: number }) {
  for (const [key, value] of Object.entries(metrics)) Object.defineProperty(element, key, { configurable: true, writable: true, value });
}

describe('useScrollEdges', () => {
  it('mép dưới ở đầu, cả hai khi giữa, mép trên khi tới cuối, không mép nào khi không cuộn được', async () => {
    const scroller = document.createElement('div');
    const top = document.createElement('div');
    const bottom = document.createElement('div');
    setMetrics(scroller, { scrollHeight: 500, clientHeight: 100, scrollTop: 0 });
    const { unmount } = renderHook(() => useScrollEdges({ current: scroller }, { current: top }, { current: bottom }));
    const edges = () => ({ top: top.hasAttribute('data-on'), bottom: bottom.hasAttribute('data-on') });

    // Lần đầu tính ở khung hình kế sau khi gắn (không đo layout giữa lúc vẽ): chưa cần sự kiện scroll.
    expect(edges()).toEqual({ top: false, bottom: false });
    await waitFor(() => expect(edges()).toEqual({ top: false, bottom: true }));

    const scrollTo = async (scrollTop: number, scrollHeight = 500) => {
      setMetrics(scroller, { scrollHeight, clientHeight: 100, scrollTop });
      await act(async () => { scroller.dispatchEvent(new Event('scroll')); });
    };
    await scrollTo(200);
    await waitFor(() => expect(edges()).toEqual({ top: true, bottom: true }));
    await scrollTo(400);
    await waitFor(() => expect(edges()).toEqual({ top: true, bottom: false }));
    await scrollTo(0, 100);
    await waitFor(() => expect(edges()).toEqual({ top: false, bottom: false }));

    // Gỡ listener khi unmount: cuộn sau đó không đổi mép nữa.
    unmount();
    await scrollTo(200);
    await new Promise((resolve) => requestAnimationFrame(resolve));
    expect(edges()).toEqual({ top: false, bottom: false });
  });
});
