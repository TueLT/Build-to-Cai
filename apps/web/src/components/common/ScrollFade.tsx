import React, { useEffect, useRef, useState } from 'react';

/**
 * Vùng cuộn không thanh cuộn, mép trên/dưới mờ dần ở phía còn nội dung khuất — cùng kiểu luồng tin của màn chat
 * (`.chat-edge` trong styles.css: hai lớp gradient đè lên vùng cuộn, không phải mask-image trên chính phần tử cuộn).
 *
 * `className` đặt trên khung ngoài (vị trí trong bố cục cha); `scrollClassName` đặt trên phần tử cuộn (kích thước,
 * `overflow-y-auto` theo breakpoint…). Ở breakpoint phần tử không cuộn thì hai mép không hiện.
 */
export function ScrollFade({ className = '', scrollClassName = '', children }: {
  className?: string;
  scrollClassName?: string;
  children: React.ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [edges, setEdges] = useState({ top: false, bottom: false });

  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    let frame = 0;
    const update = () => {
      frame = 0;
      const top = element.scrollTop > 1;
      const bottom = element.scrollHeight - element.scrollTop - element.clientHeight > 1;
      setEdges((previous) => (previous.top === top && previous.bottom === bottom ? previous : { top, bottom }));
    };
    const schedule = () => { if (!frame) frame = requestAnimationFrame(update); };
    update();
    element.addEventListener('scroll', schedule, { passive: true });
    // Nội dung đổi (tab, tải xong, ô nhập tự giãn) hoặc khung đổi cỡ thì tính lại mép.
    const resize = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(schedule) : null;
    resize?.observe(element);
    const mutation = typeof MutationObserver !== 'undefined' ? new MutationObserver(schedule) : null;
    mutation?.observe(element, { childList: true, subtree: true, attributes: true, attributeFilter: ['style', 'class', 'hidden'] });
    return () => {
      element.removeEventListener('scroll', schedule);
      resize?.disconnect();
      mutation?.disconnect();
      if (frame) cancelAnimationFrame(frame);
    };
  }, []);

  return (
    <div className={`relative ${className}`}>
      <div ref={ref} className={`no-scrollbar ${scrollClassName}`}>{children}</div>
      <div aria-hidden="true" className={`chat-edge top ${edges.top ? 'show' : ''}`} />
      <div aria-hidden="true" className={`chat-edge bottom ${edges.bottom ? 'show' : ''}`} />
    </div>
  );
}
