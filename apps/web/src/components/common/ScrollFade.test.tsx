import { act, render, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ScrollFade } from './ScrollFade';

/** jsdom không có bố cục: khai số đo cuộn của phần tử để thử mép mờ. */
function setMetrics(element: HTMLElement, metrics: { scrollHeight: number; clientHeight: number; scrollTop: number }) {
  for (const [key, value] of Object.entries(metrics)) Object.defineProperty(element, key, { configurable: true, writable: true, value });
}

const edges = (container: HTMLElement) => ({
  top: container.querySelector('.chat-edge.top')!.classList.contains('show'),
  bottom: container.querySelector('.chat-edge.bottom')!.classList.contains('show'),
});

describe('ScrollFade', () => {
  it('ẩn thanh cuộn; mép dưới mờ ở đầu, cả hai mép khi giữa, mép trên khi tới đáy, không mép nào khi không cuộn được', async () => {
    const { container } = render(<ScrollFade scrollClassName="overflow-y-auto"><p>nội dung</p></ScrollFade>);
    const scroller = container.querySelector('.no-scrollbar') as HTMLElement;
    expect(scroller).toHaveClass('overflow-y-auto');

    const scrollTo = async (scrollTop: number, scrollHeight = 500) => {
      setMetrics(scroller, { scrollHeight, clientHeight: 100, scrollTop });
      await act(async () => { scroller.dispatchEvent(new Event('scroll')); });
    };
    await scrollTo(0);
    await waitFor(() => expect(edges(container)).toEqual({ top: false, bottom: true }));
    await scrollTo(150);
    await waitFor(() => expect(edges(container)).toEqual({ top: true, bottom: true }));
    await scrollTo(400);
    await waitFor(() => expect(edges(container)).toEqual({ top: true, bottom: false }));
    await scrollTo(0, 100);
    await waitFor(() => expect(edges(container)).toEqual({ top: false, bottom: false }));
  });
});
