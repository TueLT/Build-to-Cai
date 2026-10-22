/**
 * Phím tắt toàn app (Spec 140 D5, §3). Ctrl/⌘ K chạy ở mọi nơi; phím một chữ (`?`, `/`, `n`, `g` rồi một chữ) chỉ chạy
 * khi không gõ trong ô nhập, không có dialog đang mở và không giữ phím bổ trợ (WCAG 2.1.4).
 */
import { useEffect, useRef } from 'react';

export type GoTarget = 'h' | 'i' | 't' | 'm' | 's';

export interface HotkeyHandlers {
  onPalette: () => void;
  onShortcuts: () => void;
  onFocusComposer: () => void;
  onNewConversation: () => void;
  onGo: (target: GoTarget) => void;
}

/** "g" rồi chữ thứ hai trong khoảng này mới tính là một lệnh đi tới (như GitHub, Linear, Gmail). */
export const SEQUENCE_MS = 1200;
const GO_TARGETS: readonly string[] = ['h', 'i', 't', 'm', 's'];

export const isMacPlatform = () => typeof navigator !== 'undefined'
  && /Mac|iPhone|iPad|iPod/i.test((navigator as Navigator & { userAgentData?: { platform?: string } }).userAgentData?.platform
    ?? navigator.platform ?? navigator.userAgent);

/** Nhãn phím bổ trợ theo hệ điều hành: ⌘ trên macOS, Ctrl nơi khác. */
export const modKeyLabel = () => (isMacPlatform() ? '⌘' : 'Ctrl');

function isTyping(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  // Ô nhập của dialog đang chạy hiệu ứng đóng (`inert`) còn giữ focus vài trăm ms: không tính là đang gõ.
  if (target.closest('[inert]')) return false;
  if (target.isContentEditable) return true;
  const tag = target.tagName;
  if (tag === 'TEXTAREA' || tag === 'SELECT') return true;
  if (tag !== 'INPUT') return false;
  const type = (target as HTMLInputElement).type;
  return !['checkbox', 'radio', 'button', 'submit', 'reset', 'range', 'color', 'file'].includes(type);
}

const dialogOpen = () => document.querySelector('[role="dialog"][aria-modal="true"], [role="alertdialog"]') !== null;

export function useGlobalHotkeys(handlers: HotkeyHandlers, enabled = true): void {
  const ref = useRef(handlers);
  ref.current = handlers;
  useEffect(() => {
    if (!enabled) return undefined;
    let pendingGo = 0;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.isComposing) return;
      const key = event.key.toLowerCase();
      if ((event.metaKey || event.ctrlKey) && !event.altKey && !event.shiftKey && key === 'k') {
        event.preventDefault();
        ref.current.onPalette();
        return;
      }
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      if (isTyping(event.target) || dialogOpen()) return;
      if (pendingGo && Date.now() - pendingGo <= SEQUENCE_MS && GO_TARGETS.includes(key)) {
        pendingGo = 0;
        event.preventDefault();
        ref.current.onGo(key as GoTarget);
        return;
      }
      pendingGo = 0;
      if (event.key === '?') { event.preventDefault(); ref.current.onShortcuts(); return; }
      if (event.shiftKey) return;
      if (key === '/') { event.preventDefault(); ref.current.onFocusComposer(); return; }
      if (key === 'n') { event.preventDefault(); ref.current.onNewConversation(); return; }
      if (key === 'g') pendingGo = Date.now();
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [enabled]);
}
