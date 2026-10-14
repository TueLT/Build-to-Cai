import { useSyncExternalStore } from 'react';
import { flushSync } from 'react-dom';
import { beginLayoutTransition, canAnimate, endLayoutTransition } from './motion';

/**
 * Thu/hiện sidebar trái trên desktop (nhớ trong trình duyệt — chỉ là tiện ích của người xem).
 *
 * Trạng thái nằm ở store này (không ở App): chỉ Sidebar và ShellChrome theo dõi, nên bấm thu/hiện không render lại App và trang
 * đang mở (trang hội thoại render lại mất cả trăm ms — đó là độ khựng trước khi sidebar bắt đầu trượt).
 *
 * Hiệu ứng (kiểu FLIP, không tính lại layout từng khung hình): bố cục đổi ngay một lần, sidebar và vùng nội dung lệch đúng
 * một bề rộng sidebar để khung hình đầu trông như cũ, rồi cả hai cùng trượt về chỗ bằng transform. Các pha gắn bằng
 * `data-motion` trực tiếp lên DOM (styles.css) — React không quản thuộc tính này nên không ghi đè khi render giữa chừng.
 */
const STORAGE_KEY = 'cai.sidebar.collapsed';
export const SIDEBAR_SLIDE_MS = 240; // khớp --transition-panel

function readStored(): boolean {
  try { return window.localStorage.getItem(STORAGE_KEY) === '1'; } catch { return false; }
}

let collapsed = typeof window === 'undefined' ? false : readStored();
// Trạng thái người dùng muốn (đổi ngay khi bấm); `collapsed` là trạng thái đang vẽ (thu: đổi khi trượt xong).
let target = collapsed;
const listeners = new Set<() => void>();
let cancelRunning: (() => void) | null = null;

function render(next: boolean) {
  if (next === collapsed) return;
  collapsed = next;
  flushSync(() => listeners.forEach((listener) => listener()));
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

export function useSidebarCollapsed(): boolean {
  return useSyncExternalStore(subscribe, () => collapsed, () => false);
}

export function toggleSidebarCollapsed(): void {
  // Bấm lại khi đang trượt: kết thúc ngay lượt trước ở trạng thái đích của nó rồi mới bắt đầu lượt mới.
  cancelRunning?.();
  target = !target;
  try { window.localStorage.setItem(STORAGE_KEY, target ? '1' : '0'); } catch { /* storage bị chặn */ }

  const sidebar = document.querySelector<HTMLElement>('aside.sidebar');
  const body = document.querySelector<HTMLElement>('.app-body');
  const shell = document.querySelector<HTMLElement>('.app-shell');
  if (!canAnimate() || !sidebar || !body || !shell) { render(target); return; }

  let raf1 = 0;
  let raf2 = 0;
  let timer = 0;
  // Đang trượt: báo cho nơi khác (ResizeObserver tự cuộn khung chat…) biết để bỏ qua, không giật giữa chừng — xem motion.ts.
  beginLayoutTransition();
  const clear = () => {
    delete sidebar.dataset.motion;
    delete body.dataset.motion;
    delete shell.dataset.motion;
    body.style.removeProperty('--body-shift');
    endLayoutTransition();
  };
  const finalState = target;
  cancelRunning = () => {
    cancelAnimationFrame(raf1); cancelAnimationFrame(raf2); window.clearTimeout(timer);
    render(finalState); clear(); cancelRunning = null;
  };
  const nextFrames = (callback: () => void) => {
    raf1 = requestAnimationFrame(() => { raf2 = requestAnimationFrame(callback); });
  };
  const start = (shift: number, sidebarStart: string, sidebarEnd: string, done: () => void) => {
    sidebar.dataset.motion = sidebarStart;
    body.style.setProperty('--body-shift', `${shift}px`);
    body.dataset.motion = 'shift';
    shell.dataset.motion = 'moving';
    nextFrames(() => {
      sidebar.dataset.motion = sidebarEnd;
      body.dataset.motion = 'moving';
      timer = window.setTimeout(() => { done(); clear(); cancelRunning = null; }, SIDEBAR_SLIDE_MS);
    });
  };

  if (target) {
    // Thu: sidebar rời bố cục (nổi tại chỗ), nội dung giãn hết bề ngang nhưng lệch phải đúng bằng sidebar → khung hình đầu
    // không đổi gì; rồi sidebar trượt ra trái, nội dung trượt về trái cùng lúc. Trượt xong mới ẩn hẳn cột sidebar.
    start(sidebar.offsetLeft + sidebar.offsetWidth, 'float', 'float away moving', () => render(true));
  } else {
    // Hiện: cột sidebar có lại ngay (sidebar nằm ngoài màn bên trái), nội dung đã hẹp lại nhưng lệch trái về chỗ cũ;
    // rồi sidebar trượt vào, nội dung trượt sang phải cùng lúc.
    render(false);
    start(-(sidebar.offsetLeft + sidebar.offsetWidth), 'away', 'moving', () => {});
  }
}
