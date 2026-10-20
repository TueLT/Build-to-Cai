import { useSyncExternalStore } from 'react';

/**
 * Bảng màu của app, theo từng trình duyệt như chủ đề sáng/tối (`lib/theme`; lưu localStorage, lỗi thì mặc định).
 * - `ink` (hướng A "Mực & Tín hiệu"): sidebar mực, nền giấy ấm, mực cho trạng thái chọn, cam (`--decide`) chỉ cho chỗ cần
 *   con người quyết định. Mặc định.
 * - `classic`: bảng xám trung tính trước hướng A.
 * Chỉ đổi màu; thang chữ dùng chung. Chọn riêng với sáng/tối và với style chat (`lib/chatStyle`).
 * Module ghi `data-palette` lên <html>; token của `classic` trong styles.css đọc thuộc tính đó.
 */
export type Palette = 'ink' | 'classic';

export const PALETTE_KEY = 'cai-palette';
export const PALETTES: Palette[] = ['ink', 'classic'];
const DEFAULT_PALETTE: Palette = 'ink';

function readStored(): Palette {
  try {
    const stored = window.localStorage.getItem(PALETTE_KEY);
    return PALETTES.includes(stored as Palette) ? stored as Palette : DEFAULT_PALETTE;
  } catch { return DEFAULT_PALETTE; }
}

let current: Palette = typeof window === 'undefined' ? DEFAULT_PALETTE : readStored();
const listeners = new Set<() => void>();
const notify = () => listeners.forEach((listener) => listener());
const writeDom = () => document.documentElement.setAttribute('data-palette', current);

if (typeof window !== 'undefined') {
  // Ghi ngay lúc import (trước lần render đầu) để không nháy bảng màu mặc định khi tải trang.
  writeDom();
  // Đổi ở tab khác thì tab này đổi theo.
  window.addEventListener('storage', (event) => {
    if (event.key !== PALETTE_KEY) return;
    current = readStored();
    writeDom();
    notify();
  });
}

export function setPalette(palette: Palette): void {
  current = palette;
  try { window.localStorage.setItem(PALETTE_KEY, palette); } catch { /* storage bị chặn: chỉ đổi trong phiên này */ }
  writeDom();
  notify();
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
};

export function usePalette(): Palette {
  return useSyncExternalStore(subscribe, () => current, () => DEFAULT_PALETTE);
}
