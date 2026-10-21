import { useSyncExternalStore } from 'react';

/** Khớp media query hiện tại, đổi theo khi khung nhìn đổi; môi trường không có `matchMedia` (jsdom) coi là không khớp. */
export function useMediaQuery(query: string): boolean {
  return useSyncExternalStore(
    (onChange) => {
      const media = typeof window !== 'undefined' ? window.matchMedia?.(query) : undefined;
      media?.addEventListener?.('change', onChange);
      return () => media?.removeEventListener?.('change', onChange);
    },
    () => Boolean(typeof window !== 'undefined' && window.matchMedia?.(query).matches),
    () => false,
  );
}

/** Điện thoại: cùng mốc 768px với drawer sidebar (`.sidebar-mobile-open` trong styles.css). */
export const PHONE_QUERY = '(max-width: 767px)';
