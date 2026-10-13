import { useEffect, useState, type RefObject } from 'react';

/**
 * Tiện ích chuyển động dùng chung:
 * - `usePrefersReducedMotion`: người dùng bật "giảm chuyển động" ở hệ điều hành.
 * - `subscribeFrames`: MỘT vòng `requestAnimationFrame` cho mọi animation chạy bằng JS (mascot…), chỉ chạy khi có người
 *   nghe; trước đây mỗi mascot một vòng rAF riêng, chục con trên sidebar là chục callback mỗi khung hình suốt phiên.
 * - `useInView`: phần tử có đang nằm trong vùng nhìn thấy không (khuất thì dừng animation).
 */

const REDUCED_MOTION_QUERY = '(prefers-reduced-motion: reduce)';

export function prefersReducedMotion(): boolean {
  return typeof window !== 'undefined' && typeof window.matchMedia === 'function'
    && window.matchMedia(REDUCED_MOTION_QUERY).matches;
}

export function usePrefersReducedMotion(): boolean {
  const [reduced, setReduced] = useState(prefersReducedMotion);
  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return;
    const media = window.matchMedia(REDUCED_MOTION_QUERY);
    const update = () => setReduced(media.matches);
    media.addEventListener?.('change', update);
    return () => media.removeEventListener?.('change', update);
  }, []);
  return reduced;
}

type FrameListener = (now: number) => void;
const listeners = new Set<FrameListener>();
let handle = 0;

function schedule(callback: (now: number) => void): number {
  return typeof requestAnimationFrame === 'function'
    ? requestAnimationFrame(callback)
    : window.setTimeout(() => callback(performance.now()), 16);
}

function cancel(id: number): void {
  if (typeof cancelAnimationFrame === 'function') cancelAnimationFrame(id);
  else window.clearTimeout(id);
}

function tick(now: number): void {
  handle = 0;
  for (const listener of [...listeners]) {
    try { listener(now); } catch { /* một animation lỗi không được dừng các animation khác */ }
  }
  if (listeners.size) handle = schedule(tick);
}

/** Nghe mỗi khung hình (một vòng rAF chung). Trả hàm hủy; hết người nghe thì vòng dừng. */
export function subscribeFrames(listener: FrameListener): () => void {
  listeners.add(listener);
  if (!handle) handle = schedule(tick);
  return () => {
    listeners.delete(listener);
    if (!listeners.size && handle) { cancel(handle); handle = 0; }
  };
}

/** `true` khi phần tử nằm trong vùng nhìn thấy (hoặc trình duyệt không có IntersectionObserver). */
export function useInView(ref: RefObject<Element | null>): boolean {
  const [inView, setInView] = useState(true);
  useEffect(() => {
    const element = ref.current;
    if (!element || typeof IntersectionObserver === 'undefined') return;
    const observer = new IntersectionObserver((entries) => {
      const entry = entries[entries.length - 1];
      if (entry) setInView(entry.isIntersecting);
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, [ref]);
  return inView;
}

/** Thời lượng hiệu ứng đóng của modal/popover (khớp `fadeOut`/`overlayOut` trong tailwind.config.ts). */
export const EXIT_MS = 120;

/** Chỉ chạy hiệu ứng chuyển pha (đóng modal, trượt sidebar) khi biết chắc người dùng không bật giảm chuyển động (không
 * có matchMedia — jsdom — thì không). */
export function canAnimate(): boolean {
  return typeof window !== 'undefined' && typeof window.matchMedia === 'function' && !prefersReducedMotion();
}

/**
 * Giữ phần tử thêm `ms` sau khi đóng để chạy hiệu ứng đóng (trước đây modal/popover biến mất tức thì).
 * `mounted`: còn render; `closing`: đang chạy hiệu ứng đóng (nơi dùng đổi sang lớp `animate-fadeOut`, tắt tương tác).
 */
export function usePresence(open: boolean, ms = EXIT_MS): { mounted: boolean; closing: boolean } {
  const [shown, setShown] = useState(open);
  const [closing, setClosing] = useState(false);
  if (open && (!shown || closing)) { setShown(true); setClosing(false); }
  if (!open && shown && !closing) {
    if (canAnimate()) setClosing(true);
    else setShown(false);
  }
  useEffect(() => {
    if (!closing) return;
    const timer = window.setTimeout(() => { setShown(false); setClosing(false); }, ms);
    return () => window.clearTimeout(timer);
  }, [closing, ms]);
  return { mounted: open || (shown && closing), closing: !open && shown && closing };
}
