import { useEffect, type RefObject } from 'react';

/** Trạng thái hai mép của một vùng cuộn: còn nội dung khuất phía trên / phía dưới. */
export function scrollEdgeState(element: Pick<HTMLElement, 'scrollTop' | 'clientHeight' | 'scrollHeight'>) {
  return {
    top: element.scrollTop > 0,
    // Trừ 1px: scrollTop lẻ (zoom, DPR không nguyên) làm đáy thật lệch dưới 1px.
    bottom: element.scrollTop + element.clientHeight < element.scrollHeight - 1,
  };
}

// Chỉ ghi khi đổi: mỗi lần ghi làm bẩn style/layout, khung hình sau phải tính lại cả trang (lúc vào app ResizeObserver gọi
// liên tục khi nội dung về; Spec 140 D16).
function setOn(edge: HTMLElement | null, on: boolean) {
  if (!edge || edge.hasAttribute('data-on') === on) return;
  if (on) edge.setAttribute('data-on', '');
  else edge.removeAttribute('data-on');
}

function setRight(edge: HTMLElement | null, value: string) {
  if (edge && edge.style.right !== value) edge.style.right = value;
}

/**
 * Bật/tắt hai dải mép cuộn mờ (`.scroll-edge`) theo vị trí cuộn của `scrollRef`. Đặt `data-on` thẳng lên DOM thay vì
 * setState: cuộn không render lại cây React của màn (luồng tin dài, mascot ở Trang chính).
 */
export function useScrollEdges(
  scrollRef: RefObject<HTMLElement | null>,
  topRef: RefObject<HTMLElement | null>,
  bottomRef: RefObject<HTMLElement | null>,
) {
  useEffect(() => {
    const element = scrollRef.current;
    if (!element) return;
    let frame = 0;
    const update = () => {
      frame = 0;
      const { top, bottom } = scrollEdgeState(element);
      setOn(topRef.current, top);
      setOn(bottomRef.current, bottom);
      // Dải phủ tới mép phải thì đè lên thanh cuộn; chừa đúng bề rộng thanh cuộn (0 khi thanh cuộn nổi/ẩn).
      const gutter = `${Math.max(0, element.offsetWidth - element.clientWidth)}px`;
      setRight(topRef.current, gutter);
      setRight(bottomRef.current, gutter);
    };
    const schedule = () => { if (!frame) frame = requestAnimationFrame(update); };

    // Khung đổi cỡ, hoặc nội dung đổi cao (tải xong, tin mới tới) mà không có sự kiện scroll.
    const resize = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(schedule) : null;
    let observedChild: Element | null = null;
    const observeChild = () => {
      const child = element.firstElementChild;
      if (child === observedChild) return;
      if (observedChild) resize?.unobserve(observedChild);
      observedChild = child;
      if (child) resize?.observe(child);
    };
    resize?.observe(element);
    observeChild();
    // Đổi trang trong cùng vùng cuộn (<main>) thay phần tử con đầu: chỉ nghe childList cấp một, không theo cả cây.
    const children = typeof MutationObserver !== 'undefined'
      ? new MutationObserver(() => { observeChild(); schedule(); })
      : null;
    children?.observe(element, { childList: true });

    element.addEventListener('scroll', schedule, { passive: true });
    // Lần đầu cũng chờ khung hình: đọc số đo ngay trong effect bắt trình duyệt tính layout cả trang giữa lúc React còn vẽ
    // (mở hội thoại; Spec 140 D16).
    schedule();
    return () => {
      element.removeEventListener('scroll', schedule);
      resize?.disconnect();
      children?.disconnect();
      if (frame) cancelAnimationFrame(frame);
    };
  }, [scrollRef, topRef, bottomRef]);
}
