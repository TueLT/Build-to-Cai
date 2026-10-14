import { act, render } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { HtmlCard, buildCardDocument } from './HtmlCard';
import { setThemePreference } from '../../../lib/theme';

function nonceOf(frame: HTMLIFrameElement): string {
  return /var n="([^"]+)"/.exec(frame.getAttribute('srcdoc') ?? '')?.[1] ?? '';
}

describe('HtmlCard — khung thẻ HTML của widget', () => {
  it('cô lập thẻ: sandbox chỉ cho script (không cùng origin) và CSP chặn mọi kết nối mạng', () => {
    const { container } = render(<HtmlCard html='<div class="k-stat">27</div>' title="Trạm sạc" />);
    const frame = container.querySelector('iframe')!;
    expect(frame.getAttribute('sandbox')).toBe('allow-scripts');
    const doc = frame.getAttribute('srcdoc')!;
    expect(doc).toContain("default-src 'none'");
    expect(doc).toContain('<div class="k-stat">27</div>');
  });

  it('chỉ nhận hành động từ đúng iframe và đúng nonce của thẻ', () => {
    const onAction = vi.fn();
    const { container } = render(<HtmlCard html="<p>x</p>" title="T" onAction={onAction} />);
    const frame = container.querySelector('iframe')!;
    const nonce = nonceOf(frame);
    act(() => {
      window.dispatchEvent(new MessageEvent('message', { data: { type: 'cai-card:action', prompt: 'giả mạo', nonce } }));
      window.dispatchEvent(new MessageEvent('message', {
        data: { type: 'cai-card:action', prompt: 'sai nonce', nonce: 'x' }, source: frame.contentWindow,
      }));
      window.dispatchEvent(new MessageEvent('message', {
        data: { type: 'cai-card:action', prompt: '  Giao xưởng khôi phục xe  ', nonce }, source: frame.contentWindow,
      }));
    });
    expect(onAction).toHaveBeenCalledTimes(1);
    expect(onAction).toHaveBeenCalledWith('Giao xưởng khôi phục xe');
  });

  it('co giãn theo chiều cao thẻ báo lên, có trần', () => {
    const { container } = render(<HtmlCard html="<p>x</p>" title="T" />);
    const frame = container.querySelector('iframe')!;
    const nonce = nonceOf(frame);
    act(() => {
      window.dispatchEvent(new MessageEvent('message', {
        data: { type: 'cai-card:height', height: 333, nonce }, source: frame.contentWindow,
      }));
    });
    expect(frame.style.height).toBe('333px');
    act(() => {
      window.dispatchEvent(new MessageEvent('message', {
        data: { type: 'cai-card:height', height: 99999, nonce }, source: frame.contentWindow,
      }));
    });
    expect(frame.style.height).toBe('1400px');
  });

  it('lấp đầy ô lưới (fill): cao bằng khung, nội dung dài cuộn trong thẻ, bỏ qua chiều cao thẻ báo lên', () => {
    const { container } = render(<HtmlCard html="<p>x</p>" title="T" fill />);
    const frame = container.querySelector('iframe')!;
    expect(frame.style.height).toBe('100%');
    expect(frame.getAttribute('srcdoc')).toContain('html,body{height:100%}body{overflow:auto');
    act(() => {
      window.dispatchEvent(new MessageEvent('message', {
        data: { type: 'cai-card:height', height: 333, nonce: nonceOf(frame) }, source: frame.contentWindow,
      }));
    });
    expect(frame.style.height).toBe('100%');
  });

  it('script cầu nối nằm sau nội dung của model', () => {
    const doc = buildCardDocument('<script>alert(1)</script>', 'abc', '--fg:#000');
    expect(doc.indexOf('cai-card:height')).toBeGreaterThan(doc.indexOf('alert(1)'));
  });

  it('trạng thái thẻ: nhúng trạng thái đã lưu, nhận trạng thái mới từ đúng thẻ mà không dựng lại khung', () => {
    const onStateChange = vi.fn();
    const { container } = render(
      <HtmlCard html="<p>x</p>" title="T" initialState={{ done: [true], note: '</script>' }} onStateChange={onStateChange} />);
    const frame = container.querySelector('iframe')!;
    const before = frame.getAttribute('srcdoc')!;
    expect(before).toContain('"done":[true]');
    expect(before).not.toContain('"note":"</script>"');
    const nonce = nonceOf(frame);
    act(() => {
      window.dispatchEvent(new MessageEvent('message', { data: { type: 'cai-card:state', state: { x: 1 }, nonce } }));
      window.dispatchEvent(new MessageEvent('message', {
        data: { type: 'cai-card:state', state: { added: ['Việc mới'] }, nonce }, source: frame.contentWindow,
      }));
      window.dispatchEvent(new MessageEvent('message', {
        data: { type: 'cai-card:state', state: { big: 'x'.repeat(30_000) }, nonce }, source: frame.contentWindow,
      }));
    });
    expect(onStateChange).toHaveBeenCalledTimes(1);
    expect(onStateChange).toHaveBeenCalledWith({ added: ['Việc mới'] });
    expect(frame.getAttribute('srcdoc')).toBe(before);
  });

  it('đổi theme: không dựng lại khung (giữ trạng thái thẻ), gửi token màu mới vào đúng thẻ', async () => {
    const { container } = render(<HtmlCard html="<p>x</p>" title="T" />);
    const frame = container.querySelector('iframe')!;
    const before = frame.getAttribute('srcdoc')!;
    expect(before).toContain('id="cai-theme"');
    expect(before).toContain('color-scheme:');
    const post = vi.spyOn(frame.contentWindow!, 'postMessage');
    act(() => setThemePreference(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'));
    await act(() => new Promise((resolve) => requestAnimationFrame(() => resolve(undefined))));
    expect(frame.getAttribute('srcdoc')).toBe(before);
    expect(post).toHaveBeenCalledWith(expect.objectContaining({ type: 'cai-card:theme', nonce: nonceOf(frame) }), '*');
  });
});

