import { useCallback } from 'react';

/**
 * Điều hướng bàn phím cho `role="tablist"` (mẫu WAI-ARIA): ←/→ chuyển tab (vòng tròn), Home/End về đầu/cuối, chuyển tab là
 * kích hoạt luôn. Gắn `onKeyDown` vào phần tử tablist; mỗi tab nên có `tabIndex={selected ? 0 : -1}` để Tab chỉ dừng ở tab đang chọn.
 */
export function useTablistKeys() {
  return useCallback((event: React.KeyboardEvent<HTMLElement>) => {
    if (!['ArrowRight', 'ArrowLeft', 'Home', 'End'].includes(event.key)) return;
    const tabs = Array.from(event.currentTarget.querySelectorAll<HTMLElement>('[role="tab"]'));
    if (!tabs.length) return;
    const current = tabs.indexOf(document.activeElement as HTMLElement);
    let next = Math.max(current, 0);
    if (event.key === 'ArrowRight') next = (current + 1) % tabs.length;
    else if (event.key === 'ArrowLeft') next = (current - 1 + tabs.length) % tabs.length;
    else if (event.key === 'Home') next = 0;
    else next = tabs.length - 1;
    event.preventDefault();
    tabs[next].focus();
    tabs[next].click();
  }, []);
}
