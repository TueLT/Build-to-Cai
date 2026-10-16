import { useSyncExternalStore } from 'react';
import { flushSync } from 'react-dom';

/**
 * Thu gọn sidebar trái trên desktop về thanh 64px (nhớ trong trình duyệt — chỉ là tiện ích của người xem).
 *
 * Trạng thái nằm ở store này (không ở App): chỉ Sidebar theo dõi, nên bấm thu/mở không render lại App và trang đang mở
 * (trang hội thoại render lại mất cả trăm ms).
 */
const STORAGE_KEY = 'cai.sidebar.collapsed';

function readStored(): boolean {
  try { return window.localStorage.getItem(STORAGE_KEY) === '1'; } catch { return false; }
}

let collapsed = typeof window === 'undefined' ? false : readStored();
const listeners = new Set<() => void>();

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

export function useSidebarCollapsed(): boolean {
  return useSyncExternalStore(subscribe, () => collapsed, () => false);
}

export function toggleSidebarCollapsed(): void {
  collapsed = !collapsed;
  try { window.localStorage.setItem(STORAGE_KEY, collapsed ? '1' : '0'); } catch { /* storage bị chặn */ }
  flushSync(() => listeners.forEach((listener) => listener()));
}
