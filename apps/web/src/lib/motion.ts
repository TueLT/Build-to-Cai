import { useEffect, useState, type RefObject } from 'react';

/**
 * Tiện ích chuyển động dùng chung:
 * - `usePrefersReducedMotion`: người dùng bật "giảm chuyển động" ở hệ điều hành.
 * - `subscribeFrames`: MỘT vòng `requestAnimationFrame` cho animation cần mượt từng khung hình (chữ đang stream…), chỉ
 *   chạy khi có người nghe.
 * - `subscribeSpriteTicks`: đồng hồ của sprite (mascot 6–10 fps), không dùng rAF.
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

/**
 * Đồng hồ sprite: một `setInterval` chung cho mỗi tốc độ khung hình. Trước đây mascot nghe vòng rAF 60 Hz chỉ để đổi
 * hình 6–10 lần mỗi giây, nên trình duyệt dựng một khung hình mỗi lần rAF: ~13% luồng chính ở mọi trang có thanh bên
 * khi CPU chậm 4× (Spec 140 D16). Tab ẩn thì bỏ nhịp. Trả hàm hủy; hết người nghe thì dừng timer.
 */
const spriteClocks = new Map<number, { timer: number; listeners: Set<() => void> }>();

export function subscribeSpriteTicks(fps: number, listener: () => void): () => void {
  let clock = spriteClocks.get(fps);
  if (!clock) {
    const listeners = new Set<() => void>();
    const timer = window.setInterval(() => {
      if (document.hidden) return;
      for (const tick of [...listeners]) {
        try { tick(); } catch { /* một animation lỗi không được dừng các animation khác */ }
      }
    }, 1000 / fps);
    clock = { timer, listeners };
    spriteClocks.set(fps, clock);
  }
  const own = clock;
  own.listeners.add(listener);
  return () => {
    own.listeners.delete(listener);
    if (!own.listeners.size && spriteClocks.get(fps) === own) {
      window.clearInterval(own.timer);
      spriteClocks.delete(fps);
    }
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
 * Cờ dùng chung: một vùng lớn (sidebar…) đang trượt bằng transform mà KHÔNG animate độ rộng thật (kỹ thuật FLIP —
 * đổi kích thước tức thì, chỉ vị trí vẽ trượt mượt, để khỏi tính lại layout mỗi khung hình). Nơi khác quan sát kích
 * thước bằng `ResizeObserver` (ví dụ khung chat tự cuộn xuống đáy khi nội dung cao lên) cần bỏ qua lúc này, vì thay
 * đổi họ thấy chỉ là do layout đổi tức thì chứ không phải nội dung thật sự đổi — phản ứng ngay sẽ giật giữa lúc đang
 * trượt. Bắn sự kiện `cai:layout-settled` khi xong để nơi đó tự chỉnh lại một lần cho đúng trạng thái cuối.
 */
let layoutTransitioning = false;
export function isLayoutTransitioning(): boolean { return layoutTransitioning; }
export function beginLayoutTransition(): void { layoutTransitioning = true; }
export function endLayoutTransition(): void {
  layoutTransitioning = false;
  if (typeof window !== 'undefined') window.dispatchEvent(new Event('cai:layout-settled'));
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
