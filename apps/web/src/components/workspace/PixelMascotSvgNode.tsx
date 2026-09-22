import React from 'react';
import {
  SCHEMES,
  PALETTE,
  GRID,
  CHARACTER_CENTER_COL,
  frameRows,
  getFrameBBox,
  MascotSchemeName,
} from '../../lib/mascotSprites';

export type MascotActionFrame = 'idle' | 'laptop' | 'mailA';

export interface PixelMascotSvgNodeProps {
  frame?: MascotActionFrame;
  scheme?: MascotSchemeName | string;
  scale?: number;
  cx?: number;
  topY?: number;
  className?: string;
  /** Cột (grid unit) mà `cx` neo vào — mặc định CHARACTER_CENTER_COL để đầu/thân không rung khi
      đổi frame lúc chạy hoạt ảnh. Avatar tĩnh truyền vào giữa bounding box thật của đúng frame đó
      để mascot nằm chính giữa khung, xem PixelMascotAvatar. */
  anchorCol?: number;
}

export const PixelMascotSvgNode: React.FC<PixelMascotSvgNodeProps> = ({
  frame = 'idle',
  scheme = 'phosphor',
  scale = 2.7,
  cx,
  topY,
  className = '',
  anchorCol = CHARACTER_CENTER_COL,
}) => {
  const { rows, dy } = frameRows(frame);
  const palette = SCHEMES[scheme as MascotSchemeName] || PALETTE;

  // Chuyển pixel map thành các đoạn horizontal rect để tối ưu vector SVG
  const rects: { x: number; y: number; w: number; color: string }[] = [];

  rows.forEach((row, r) => {
    let startC = -1;
    let currentColor = '';

    for (let c = 0; c <= row.length; c++) {
      const char = c < row.length ? row[c] : '.';
      const color = char !== '.' && palette[char] ? palette[char] : '';

      if (color === currentColor) continue;

      if (currentColor && startC !== -1) {
        rects.push({
          x: startC,
          y: r + dy,
          w: c - startC,
          color: currentColor,
        });
      }

      startC = c;
      currentColor = color;
    }
  });

  // Neo theo `anchorCol` — mặc định cột trung tâm của đầu/thân (không đổi giữa các frame), không
  // dùng GRID.w/2 — xem ghi chú ở CHARACTER_CENTER_COL trong lib/mascotSprites.ts.
  const leftX = cx !== undefined ? cx - anchorCol * scale : 0;
  const posY = topY !== undefined ? topY : 0;

  return (
    <g
      className={className}
      transform={`translate(${leftX}, ${posY}) scale(${scale})`}
      shapeRendering="crispEdges"
    >
      {rects.map((rc, idx) => (
        <rect
          key={idx}
          x={rc.x}
          y={rc.y}
          width={rc.w}
          height={1}
          fill={rc.color}
        />
      ))}
    </g>
  );
};

export const PixelMascotAvatar: React.FC<{
  frame?: MascotActionFrame;
  scheme?: string;
  size?: number;
  className?: string;
}> = ({ frame = 'idle', scheme = 'phosphor', size = 44, className = '' }) => {
  const scale = size / GRID.w;

  // Khung lưới 26x24 rộng hơn phần "mực" thật của mascot (khác nhau tuỳ frame), nên canh giữa
  // theo bounding box thật thay vì giả định nội dung phủ đủ khung — tránh mascot lệch trong avatar.
  // Neo `cx`/`topY` đúng vào tâm bbox của frame này (anchorCol khác mặc định CHARACTER_CENTER_COL
  // dùng cho hoạt ảnh) để avatar tĩnh nằm chính giữa khung.
  const bbox = getFrameBBox(frame);
  const contentMidC = (bbox.minCol + bbox.maxCol + 1) / 2;
  const contentMidR = (bbox.minRow + bbox.maxRow + 1) / 2;
  const cx = size / 2;
  const topY = size / 2 - contentMidR * scale;

  return (
    <div
      className={`flex items-center justify-center overflow-hidden rounded-xl bg-slate-100 dark:bg-zinc-800 border border-slate-200 dark:border-zinc-700 ${className}`}
      style={{ width: size, height: size }}
    >
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} className="overflow-visible">
        <PixelMascotSvgNode
          frame={frame}
          scheme={scheme}
          scale={scale}
          cx={cx}
          topY={topY}
          anchorCol={contentMidC}
        />
      </svg>
    </div>
  );
};
