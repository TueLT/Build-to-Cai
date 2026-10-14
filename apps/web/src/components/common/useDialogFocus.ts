import { useEffect, useRef, type RefObject } from 'react';

const FOCUSABLE = [
  'a[href]',
  'button:not([disabled])',
  'input:not([disabled]):not([type="hidden"])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  '[tabindex]:not([tabindex="-1"])',
  '[contenteditable="true"]',
].join(',');

function focusableIn(root: HTMLElement): HTMLElement[] {
  return Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(
    (element) => !element.closest('[inert], [hidden], [aria-hidden="true"]')
  );
}

export interface DialogFocusOptions {
  active: boolean;
  /** Esc đóng dialog; bỏ trống thì Esc không làm gì. */
  onEscape?: () => void;
  /** Phần tử nhận focus khi mở; mặc định là chính khung dialog (cần `tabIndex={-1}`). */
  initialFocus?: RefObject<HTMLElement | null>;
}

/**
 * Hành vi bàn phím chung của dialog modal: chuyển focus vào khi mở, Esc đóng, Tab/Shift+Tab chỉ đi vòng trong
 * khung, khóa cuộn trang và trả focus về phần tử đã mở khi đóng. Esc gọi `preventDefault` để handler Esc khác
 * (ví dụ tạm dừng agent trong hội thoại) bỏ qua.
 */
export function useDialogFocus(ref: RefObject<HTMLElement | null>, { active, onEscape, initialFocus }: DialogFocusOptions) {
  const onEscapeRef = useRef(onEscape);
  onEscapeRef.current = onEscape;

  useEffect(() => {
    if (!active) return;
    const previous = document.activeElement as HTMLElement | null;
    const originalOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    (initialFocus?.current ?? ref.current)?.focus();

    const onKeyDown = (event: KeyboardEvent) => {
      const root = ref.current;
      if (!root) return;
      if (event.key === 'Escape') {
        if (event.defaultPrevented || !onEscapeRef.current) return;
        event.preventDefault();
        onEscapeRef.current();
        return;
      }
      if (event.key !== 'Tab') return;
      const items = focusableIn(root);
      if (items.length === 0) {
        event.preventDefault();
        root.focus();
        return;
      }
      const first = items[0];
      const last = items[items.length - 1];
      const current = document.activeElement as HTMLElement | null;
      const inside = current ? root.contains(current) : false;
      if (event.shiftKey && (!inside || current === first || current === root)) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && (!inside || current === last)) {
        event.preventDefault();
        first.focus();
      }
    };

    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      document.body.style.overflow = originalOverflow;
      previous?.focus?.();
    };
    // `initialFocus` là ref ổn định; chỉ chạy lại khi dialog mở/đóng.
  }, [active, ref]);
}
