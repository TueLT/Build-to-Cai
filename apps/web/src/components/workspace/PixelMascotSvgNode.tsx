import React from 'react';
import {
  SCHEMES,
  PALETTE,
  GRID,
  CHARACTER_CENTER_COL,
  frameRows,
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
}

export const PixelMascotSvgNode: React.FC<PixelMascotSvgNodeProps> = ({
  frame = 'idle',
  scheme = 'phosphor',
  scale = 2.7,
  cx,
  topY,
  className = '',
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

  // Neo theo cột trung tâm của đầu/thân (không đổi giữa các frame), không dùng GRID.w/2 — xem
  // ghi chú ở CHARACTER_CENTER_COL trong lib/mascotSprites.ts.
  const leftX = cx !== undefined ? cx - CHARACTER_CENTER_COL * scale : 0;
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
  const scale = size / 26;
  const svgH = GRID.h * scale;

  return (
    <div
      className={`flex items-center justify-center overflow-hidden rounded-xl bg-slate-100 dark:bg-zinc-800 border border-slate-200 dark:border-zinc-700 ${className}`}
      style={{ width: size, height: size }}
    >
      <svg
        width={size}
        height={svgH}
        viewBox={`0 0 ${GRID.w * scale} ${GRID.h * scale}`}
        className="overflow-visible"
      >
        <PixelMascotSvgNode
          frame={frame}
          scheme={scheme}
          scale={scale}
          cx={(GRID.w * scale) / 2}
          topY={0}
        />
      </svg>
    </div>
  );
};
