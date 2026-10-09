import { flushSync } from 'react-dom';
import { useSyncExternalStore } from 'react';

/**
 * Giao diện sáng/tối, theo từng trình duyệt (lưu localStorage, lỗi thì dùng mặc định):
 * - `system`: theo cài đặt của hệ điều hành (và đổi theo khi hệ điều hành đổi). Mặc định.
 * - `light` / `dark`: chọn cố định.
 * Theme hiệu lực (`light` | `dark`) được ghi vào `data-theme` + class `dark` trên <html> (CSS chỉ biết hai giá trị này).
 */
export type ThemePreference = 'system' | 'light' | 'dark';
export type ResolvedTheme = 'light' | 'dark';

export const THEME_KEY = 'cai-theme';
export const THEME_PREFERENCES: ThemePreference[] = ['system', 'light', 'dark'];
const DEFAULT_PREFERENCE: ThemePreference = 'system';
const DARK_QUERY = '(prefers-color-scheme: dark)';

function readStored(): ThemePreference {
  try {
    const stored = window.localStorage.getItem(THEME_KEY);
    return THEME_PREFERENCES.includes(stored as ThemePreference) ? stored as ThemePreference : DEFAULT_PREFERENCE;
  } catch { return DEFAULT_PREFERENCE; }
}

const systemDark = () => typeof window !== 'undefined' && Boolean(window.matchMedia?.(DARK_QUERY).matches);
const resolve = (preference: ThemePreference): ResolvedTheme =>
  preference === 'system' ? (systemDark() ? 'dark' : 'light') : preference;

let preference: ThemePreference = typeof window === 'undefined' ? DEFAULT_PREFERENCE : readStored();
let resolved: ResolvedTheme = resolve(preference);
const listeners = new Set<() => void>();
const notify = () => listeners.forEach((listener) => listener());

function writeDom(theme: ResolvedTheme): void {
  const root = document.documentElement;
  if (theme === 'dark') {
    root.setAttribute('data-theme', 'dark');
    root.classList.add('dark');
  } else {
    root.removeAttribute('data-theme');
    root.classList.remove('dark');
  }
}

/**
 * Đổi theme cùng một khung hình: `.theme-switching` tắt transition để các phần tử có `transition: background/color`
 * không đổi màu chậm hơn phần còn lại. Trình duyệt có View Transitions thì crossfade cả trang giữa ảnh cũ và mới.
 */
function applyResolved(theme: ResolvedTheme, animate: boolean): void {
  if (theme === resolved && document.documentElement.dataset.theme === (theme === 'dark' ? 'dark' : undefined)) return;
  const root = document.documentElement;
  const apply = () => {
    root.classList.add('theme-switching');
    flushSync(() => { resolved = theme; notify(); });
    writeDom(theme);
    // Ép tính lại style khi transition còn tắt, rồi mới bật lại.
    void window.getComputedStyle(root).backgroundColor;
    window.setTimeout(() => root.classList.remove('theme-switching'), 0);
  };
  const reduceMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
  if (animate && typeof document.startViewTransition === 'function' && !reduceMotion) {
    document.startViewTransition(apply);
  } else {
    apply();
  }
}

export function setThemePreference(next: ThemePreference): void {
  preference = next;
  try { window.localStorage.setItem(THEME_KEY, next); } catch { /* storage bị chặn: chỉ đổi trong phiên này */ }
  applyResolved(resolve(next), true);
  notify();
}

if (typeof window !== 'undefined') {
  writeDom(resolved);
  // Hệ điều hành đổi sáng/tối → theo, nếu đang ở chế độ "theo hệ thống".
  window.matchMedia?.(DARK_QUERY).addEventListener?.('change', () => {
    if (preference === 'system') applyResolved(resolve('system'), true);
  });
  // Đổi ở tab khác thì tab này đổi theo.
  window.addEventListener('storage', (event) => {
    if (event.key !== THEME_KEY) return;
    preference = readStored();
    applyResolved(resolve(preference), false);
    notify();
  });
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
};

export function useThemePreference(): ThemePreference {
  return useSyncExternalStore(subscribe, () => preference, () => DEFAULT_PREFERENCE);
}

export function useResolvedTheme(): ResolvedTheme {
  return useSyncExternalStore(subscribe, () => resolved, () => 'light');
}
