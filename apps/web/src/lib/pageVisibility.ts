import { useRef, useSyncExternalStore } from 'react';

/**
 * Tab trình duyệt đang ẩn (chuyển tab khác, thu nhỏ cửa sổ): dừng các lần đọc lại định kỳ và đọc theo event SSE, hiện
 * lại thì đọc bù một lần. Trước đây polling (chế độ fallback) và mọi lần đọc theo `revision` vẫn chạy khi không ai xem.
 */

export function isPageHidden(): boolean {
  return typeof document !== 'undefined' && document.visibilityState === 'hidden';
}

function subscribe(onChange: () => void): () => void {
  document.addEventListener('visibilitychange', onChange);
  return () => document.removeEventListener('visibilitychange', onChange);
}

export function usePageVisible(): boolean {
  return useSyncExternalStore(subscribe, () => !isPageHidden(), () => true);
}

/** Chạy `callback` ngay nếu trang đang hiện, không thì đợi tới lúc hiện lại. Trả hàm hủy. */
export function whenPageVisible(callback: () => void): () => void {
  if (!isPageHidden()) { callback(); return () => {}; }
  const onChange = () => {
    if (isPageHidden()) return;
    document.removeEventListener('visibilitychange', onChange);
    callback();
  };
  document.addEventListener('visibilitychange', onChange);
  return () => document.removeEventListener('visibilitychange', onChange);
}

/** `setTimeout` chỉ bắn khi trang đang hiện: hết hạn lúc tab ẩn thì chờ tới khi hiện lại. Trả hàm hủy. */
export function visibleTimeout(callback: () => void, ms: number): () => void {
  let cancelWait = () => {};
  const timer = window.setTimeout(() => { cancelWait = whenPageVisible(callback); }, ms);
  return () => { window.clearTimeout(timer); cancelWait(); };
}

/**
 * `revision` của stream nhưng "đóng băng" khi `active = false` (panel đang ẩn) hoặc tab trình duyệt ẩn: dùng làm
 * dependency đọc lại thì không đọc lúc không ai xem; hiện lại mà revision đã đổi thì đọc bù đúng một lần.
 */
export function useVisibleRevision(revision: number, active = true): number {
  const visible = usePageVisible();
  const shown = useRef(revision);
  if (active && visible) shown.current = revision;
  return shown.current;
}
