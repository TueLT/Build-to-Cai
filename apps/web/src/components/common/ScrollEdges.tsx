import React, { useRef } from 'react';
import { useScrollEdges } from '../../lib/scrollEdges';

/**
 * Mép cuộn mờ kiểu Claude/macOS 26 cho `scrollRef`: dải trên hiện khi đã cuộn khỏi đầu, dải dưới khi còn nội dung bên
 * dưới. Đặt cạnh vùng cuộn (không bên trong) trong một cha `position: relative` không cuộn, để không đổi scrollHeight.
 */
export function ScrollEdges({ scrollRef, edges = 'both', topHeight, bottomHeight }: {
  scrollRef: React.RefObject<HTMLElement | null>;
  /** `top`: vùng đã có nền đặc ở đáy (thanh giao việc của Trang chính), mép dưới thừa. */
  edges?: 'both' | 'top';
  topHeight?: string;
  bottomHeight?: string;
}) {
  const topRef = useRef<HTMLDivElement>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  useScrollEdges(scrollRef, topRef, bottomRef);
  return (
    <>
      <div ref={topRef} aria-hidden="true" className="scroll-edge" data-edge="top"
        style={topHeight ? { '--edge-h': topHeight } as React.CSSProperties : undefined} />
      {edges === 'both' && (
        <div ref={bottomRef} aria-hidden="true" className="scroll-edge" data-edge="bottom"
          style={bottomHeight ? { '--edge-h': bottomHeight } as React.CSSProperties : undefined} />
      )}
    </>
  );
}
