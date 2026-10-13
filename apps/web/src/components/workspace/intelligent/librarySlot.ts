import { useSyncExternalStore } from 'react';

/**
 * Chỗ gắn thư viện widget trong Inspector (panel phải). Inspector chỉ dựng một khung trống và đăng ký phần tử ở đây;
 * workspace render nội dung thư viện vào đó bằng portal, nên state (pool, widget đang dựng, kéo thả) vẫn ở một chỗ.
 */
let slot: HTMLElement | null = null;
const listeners = new Set<() => void>();

export function setWidgetLibrarySlot(element: HTMLElement | null) {
  if (slot === element) return;
  slot = element;
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useWidgetLibrarySlot(): HTMLElement | null {
  return useSyncExternalStore(subscribe, () => slot, () => null);
}
