import { act, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { StreamingDraft } from './StreamingDraft';

/** Bật animate (matchMedia có, không giảm chuyển động) và giữ các khung hình để chạy tay với giờ tăng 16ms. */
function animatedFrames(reduced = false) {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: reduced && query.includes('reduce'), media: query, addEventListener: () => {}, removeEventListener: () => {},
  }));
  const frames: FrameRequestCallback[] = [];
  let now = 0;
  vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => frames.push(callback));
  vi.stubGlobal('cancelAnimationFrame', () => {});
  const run = (count: number) => act(() => {
    for (let index = 0; index < count; index += 1) {
      now += 16;
      for (const callback of frames.splice(0)) callback(now);
    }
  });
  return { run, frames };
}

const shownText = () => screen.getByTestId('draft').textContent ?? '';
const TEXT = 'Quy trinh bao duong dinh ky xe dien cho doi xe, gom kiem tra pin, phanh va lop.';

function draft(text: string, done = false, onProgress?: () => void) {
  return <div data-testid="draft"><StreamingDraft text={text} done={done} onProgress={onProgress} /></div>;
}

describe('StreamingDraft', () => {
  it('nhả chữ dần theo khung hình rồi đuổi kịp, khung hình dừng khi hết chữ chờ', () => {
    const { run, frames } = animatedFrames();
    const onProgress = vi.fn();
    render(draft(TEXT, false, onProgress));
    expect(shownText()).toBe('');
    run(1);
    const first = shownText().length;
    expect(first).toBeGreaterThan(0);
    expect(first).toBeLessThan(TEXT.length);
    run(60);
    expect(shownText()).toBe(TEXT);
    expect(onProgress).toHaveBeenCalled();
    // Đuổi kịp thì không hẹn khung hình nữa.
    run(1);
    expect(frames).toHaveLength(0);
  });

  it('chữ mới tới khi đã đuổi kịp: chạy lại và nhả tiếp từ chỗ cũ', () => {
    const { run } = animatedFrames();
    const { rerender } = render(draft('Mot hai ba'));
    run(60);
    expect(shownText()).toBe('Mot hai ba');
    rerender(draft('Mot hai ba bon nam sau bay tam chin muoi'));
    expect(shownText()).toBe('Mot hai ba');
    run(60);
    expect(shownText()).toBe('Mot hai ba bon nam sau bay tam chin muoi');
  });

  it('người dùng bật giảm chuyển động: hiện đủ chữ ngay', () => {
    animatedFrames(true);
    render(draft(TEXT));
    expect(shownText()).toBe(TEXT);
  });
});
