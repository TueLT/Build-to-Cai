import { renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { useGlobalHotkeys } from './hotkeys';

/** Spec 140 D5: phím tắt toàn app; phím một chữ không chạy khi đang gõ hoặc khi có dialog. */
function press(key: string, init: KeyboardEventInit = {}, target: EventTarget = document.body) {
  target.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true, ...init }));
}

function setup() {
  const handlers = {
    onPalette: vi.fn(), onShortcuts: vi.fn(), onFocusComposer: vi.fn(), onNewConversation: vi.fn(), onGo: vi.fn(),
  };
  renderHook(() => useGlobalHotkeys(handlers));
  return handlers;
}

afterEach(() => { document.body.innerHTML = ''; });

describe('useGlobalHotkeys', () => {
  it('Ctrl/⌘ K mở bảng lệnh cả khi đang gõ', () => {
    const handlers = setup();
    const input = document.body.appendChild(document.createElement('input'));
    press('k', { ctrlKey: true }, input);
    press('K', { metaKey: true });
    expect(handlers.onPalette).toHaveBeenCalledTimes(2);
  });

  it('? / n và g rồi chữ thứ hai', () => {
    const handlers = setup();
    press('?', { shiftKey: true });
    press('/');
    press('n');
    press('g');
    press('t');
    expect(handlers.onShortcuts).toHaveBeenCalledTimes(1);
    expect(handlers.onFocusComposer).toHaveBeenCalledTimes(1);
    expect(handlers.onNewConversation).toHaveBeenCalledTimes(1);
    expect(handlers.onGo).toHaveBeenCalledWith('t');
    press('t');  // "t" một mình không làm gì
    expect(handlers.onGo).toHaveBeenCalledTimes(1);
  });

  it('ô nhập của dialog đang đóng (inert) không chặn phím một chữ', () => {
    const handlers = setup();
    const closing = document.body.appendChild(document.createElement('div'));
    closing.setAttribute('inert', '');
    const input = closing.appendChild(document.createElement('input'));
    press('?', { shiftKey: true }, input);
    expect(handlers.onShortcuts).toHaveBeenCalledTimes(1);
  });

  it('phím một chữ bỏ qua khi đang gõ, có phím bổ trợ, hoặc có dialog mở', () => {
    const handlers = setup();
    const textarea = document.body.appendChild(document.createElement('textarea'));
    press('n', {}, textarea);
    press('n', { altKey: true });
    const dialog = document.body.appendChild(document.createElement('div'));
    dialog.setAttribute('role', 'dialog');
    dialog.setAttribute('aria-modal', 'true');
    press('n');
    press('?', { shiftKey: true });
    expect(handlers.onNewConversation).not.toHaveBeenCalled();
    expect(handlers.onShortcuts).not.toHaveBeenCalled();
  });
});
