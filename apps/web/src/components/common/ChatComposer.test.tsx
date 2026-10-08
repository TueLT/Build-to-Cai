import { act, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ChatComposer } from './ChatComposer';

function renderComposer(props: Partial<React.ComponentProps<typeof ChatComposer>> = {}) {
  return render(
    <ChatComposer value="" onChange={() => {}} onSubmit={() => {}} ariaLabel="Soạn tin" trailing={null}
      placeholder="Nhập tin nhắn" {...props} />,
  );
}

describe('ChatComposer placeholder hints', () => {
  beforeEach(() => { vi.useFakeTimers(); });
  afterEach(() => { vi.useRealTimers(); });

  it('đứng yên khi không có gợi ý phụ', () => {
    renderComposer();
    act(() => { vi.advanceTimersByTime(20000); });
    expect(screen.getByLabelText('Soạn tin')).toHaveAttribute('placeholder', 'Nhập tin nhắn');
  });

  it('luân phiên placeholder rồi gợi ý phụ khi ô trống', () => {
    renderComposer({ placeholderHints: ['Gõ @ để nhắc', 'Gõ / để chọn skill'] });
    const input = screen.getByLabelText('Soạn tin');
    expect(input).toHaveAttribute('placeholder', 'Nhập tin nhắn');
    act(() => { vi.advanceTimersByTime(5000); });
    expect(input).toHaveAttribute('placeholder', 'Gõ @ để nhắc');
    act(() => { vi.advanceTimersByTime(5000); });
    expect(input).toHaveAttribute('placeholder', 'Gõ / để chọn skill');
    act(() => { vi.advanceTimersByTime(5000); });
    expect(input).toHaveAttribute('placeholder', 'Nhập tin nhắn');
  });

  it('có chữ hoặc bị khoá thì không đổi gợi ý', () => {
    const { rerender } = renderComposer({ placeholderHints: ['Gõ @ để nhắc'], value: 'xin chào' });
    act(() => { vi.advanceTimersByTime(10000); });
    expect(screen.getByLabelText('Soạn tin')).toHaveAttribute('placeholder', 'Nhập tin nhắn');
    rerender(
      <ChatComposer value="" onChange={() => {}} onSubmit={() => {}} ariaLabel="Soạn tin" trailing={null}
        placeholder="Nhập tin nhắn" placeholderHints={['Gõ @ để nhắc']} disabled />,
    );
    act(() => { vi.advanceTimersByTime(10000); });
    expect(screen.getByLabelText('Soạn tin')).toHaveAttribute('placeholder', 'Nhập tin nhắn');
  });
});
