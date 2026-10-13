import { prefersReducedMotion } from './motion';

/**
 * Chuyển trang có crossfade ngắn ở vùng nội dung (`<main>`), sidebar và thanh trên đứng yên — xem
 * `.route-transition` trong styles.css. Dùng View Transitions của trình duyệt (cùng cách đổi theme ở lib/theme.ts);
 * không có API, người dùng bật giảm chuyển động hoặc tab đang ẩn thì chuyển thẳng như trước.
 *
 * React Router 7 (`<BrowserRouter>`) cập nhật route trong `startTransition`, nên `flushSync` không ép được DOM mới ngay;
 * thay vào đó callback của view transition chờ tới khi App báo route mới đã commit (`notifyRouteCommitted`, gọi trong
 * `useLayoutEffect` theo `location.key` — trước khi trình duyệt vẽ). Có hạn chờ để không bao giờ treo màn hình.
 */

const COMMIT_TIMEOUT_MS = 300;
const ROOT_CLASS = 'route-transition';

type ViewTransitionLike = { finished: Promise<unknown> };
type DocumentWithViewTransition = Document & { startViewTransition?: (update: () => Promise<void> | void) => ViewTransitionLike };

let pendingCommit: (() => void) | null = null;

export function notifyRouteCommitted(): void {
  const resolve = pendingCommit;
  pendingCommit = null;
  resolve?.();
}

export function withRouteTransition(navigate: () => void): void {
  const doc = document as DocumentWithViewTransition;
  if (typeof doc.startViewTransition !== 'function' || prefersReducedMotion() || doc.visibilityState === 'hidden') {
    navigate();
    return;
  }
  // Lần chuyển trước chưa xong (bấm liên tiếp): bỏ chờ, chuyển ngay.
  notifyRouteCommitted();
  const root = doc.documentElement;
  root.classList.add(ROOT_CLASS);
  let transition: ViewTransitionLike;
  try {
    transition = doc.startViewTransition(() => new Promise<void>((resolve) => {
      const timer = window.setTimeout(() => { if (pendingCommit === done) pendingCommit = null; resolve(); }, COMMIT_TIMEOUT_MS);
      const done = () => { window.clearTimeout(timer); resolve(); };
      pendingCommit = done;
      navigate();
    }));
  } catch {
    root.classList.remove(ROOT_CLASS);
    navigate();
    return;
  }
  void transition.finished.catch(() => {}).finally(() => root.classList.remove(ROOT_CLASS));
}
