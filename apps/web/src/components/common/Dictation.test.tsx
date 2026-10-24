import { act, fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ChatComposer } from './ChatComposer';
import { insertAt } from './Dictation';
import * as Toaster from './Toaster';

/** SpeechRecognition giả: test tự bắn kết quả/lỗi; `last` là phiên vừa tạo. */
class FakeRecognition {
  static last: FakeRecognition | null = null;
  lang = '';
  continuous = false;
  interimResults = false;
  onresult: ((event: unknown) => void) | null = null;
  onerror: ((event: { error: string }) => void) | null = null;
  onend: (() => void) | null = null;
  started = false;
  constructor() { FakeRecognition.last = this; }
  start() { this.started = true; }
  stop() { this.started = false; this.onend?.(); }
  abort() { this.started = false; this.onend?.(); }
  emit(results: Array<{ text: string; final: boolean }>) {
    this.onresult?.({ resultIndex: 0, results: results.map((r) => ({ isFinal: r.final, 0: { transcript: r.text } })) });
  }
}

function Harness({ initial = '', dictation = true, onSubmit = () => {} }: { initial?: string; dictation?: boolean; onSubmit?: () => void }) {
  const [value, setValue] = useState(initial);
  return (
    <ChatComposer value={value} onChange={setValue} onSubmit={(event) => { event.preventDefault(); onSubmit(); }}
      ariaLabel="Soạn tin" trailing={<button type="submit">Gửi</button>} dictation={dictation} />
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
  FakeRecognition.last = null;
});

describe('insertAt', () => {
  it('chèn vào giữa chữ, thêm khoảng trắng khi dính chữ, trả vị trí con trỏ sau chữ chèn', () => {
    expect(insertAt('', 0, 0, 'xin chào')).toEqual({ value: 'xin chào', caret: 8 });
    expect(insertAt('Báo cáo', 7, 7, 'tuần này')).toEqual({ value: 'Báo cáo tuần này', caret: 16 });
    expect(insertAt('Gửi  nhé', 4, 4, 'Lan')).toEqual({ value: 'Gửi Lan nhé', caret: 7 });
    expect(insertAt('abc xyz', 0, 3, 'mới')).toEqual({ value: 'mới xyz', caret: 3 });
  });
});

describe('ChatComposer — đọc chính tả (Spec 140 D14)', () => {
  it('trình duyệt không hỗ trợ hoặc ô không bật đọc chính tả thì không có nút micro', () => {
    const { unmount } = render(<Harness />);
    expect(screen.queryByRole('button', { name: 'Đọc chính tả' })).not.toBeInTheDocument();
    unmount();
    vi.stubGlobal('webkitSpeechRecognition', FakeRecognition);
    render(<Harness dictation={false} />);
    expect(screen.queryByRole('button', { name: 'Đọc chính tả' })).not.toBeInTheDocument();
  });

  it('bấm micro: nghe tiếng Việt, chữ tạm hiện mờ, câu chốt chèn vào ô; bấm lại thì dừng', () => {
    vi.stubGlobal('webkitSpeechRecognition', FakeRecognition);
    render(<Harness initial="Nhắc" />);
    const mic = screen.getByRole('button', { name: 'Đọc chính tả' });
    expect(mic).toHaveAttribute('title', expect.stringContaining('cAI không lưu âm thanh'));
    fireEvent.click(mic);
    const session = FakeRecognition.last!;
    expect(session.started).toBe(true);
    expect(session.lang).toBe('vi-VN');
    expect(session.interimResults).toBe(true);
    expect(screen.getByTestId('dictation-preview')).toHaveTextContent('Đang nghe… hãy nói');
    act(() => session.emit([{ text: 'gửi báo', final: false }]));
    expect(screen.getByTestId('dictation-preview')).toHaveTextContent('gửi báo');
    act(() => session.emit([{ text: 'gửi báo cáo tuần', final: true }]));
    const input = screen.getByLabelText('Soạn tin') as HTMLTextAreaElement;
    expect(input).toHaveValue('Nhắc gửi báo cáo tuần');
    // Ô đang focus: câu chèn đúng chỗ con trỏ.
    act(() => { input.focus(); input.setSelectionRange(4, 4); });
    act(() => session.emit([{ text: 'Lan', final: true }]));
    expect(input).toHaveValue('Nhắc Lan gửi báo cáo tuần');
    const stop = screen.getByRole('button', { name: 'Dừng đọc chính tả' });
    expect(stop).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(stop);
    expect(session.started).toBe(false);
    expect(screen.queryByTestId('dictation-preview')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Đọc chính tả' })).toHaveAttribute('aria-pressed', 'false');
  });

  it('Ctrl+D trong ô nhập bật rồi tắt; gửi tin thì dừng nghe', () => {
    vi.stubGlobal('SpeechRecognition', FakeRecognition);
    const onSubmit = vi.fn();
    render(<Harness onSubmit={onSubmit} />);
    const input = screen.getByLabelText('Soạn tin');
    fireEvent.keyDown(input, { key: 'd', ctrlKey: true });
    expect(FakeRecognition.last?.started).toBe(true);
    fireEvent.keyDown(input, { key: 'D', ctrlKey: true });
    expect(FakeRecognition.last?.started).toBe(false);
    fireEvent.keyDown(input, { key: 'd', metaKey: true });
    const session = FakeRecognition.last!;
    expect(session.started).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Gửi' }));
    expect(onSubmit).toHaveBeenCalledTimes(1);
    expect(session.started).toBe(false);
  });

  it('micro bị chặn thì báo cách cho phép; không nói gì thì im lặng', () => {
    vi.stubGlobal('webkitSpeechRecognition', FakeRecognition);
    const warn = vi.spyOn(Toaster, 'toastWarning');
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'Đọc chính tả' }));
    act(() => FakeRecognition.last!.onerror?.({ error: 'no-speech' }));
    expect(warn).not.toHaveBeenCalled();
    act(() => FakeRecognition.last!.onerror?.({ error: 'not-allowed' }));
    expect(warn).toHaveBeenCalledWith(expect.stringContaining('chặn micro'));
    warn.mockRestore();
  });
});
