import { act, render } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { HtmlCard, buildCardDocument } from './HtmlCard';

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

  it('script cầu nối nằm sau nội dung của model', () => {
    const doc = buildCardDocument('<script>alert(1)</script>', 'abc', '--fg:#000');
    expect(doc.indexOf('cai-card:height')).toBeGreaterThan(doc.indexOf('alert(1)'));
  });
});
