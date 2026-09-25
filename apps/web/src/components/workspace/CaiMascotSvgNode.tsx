import React, { useEffect, useState } from 'react';
import {
  CaiMascotAnim,
  CaiMascotColor,
  MASCOT_ANIMS,
  MASCOT_COLORS,
  MASCOT_FRAME_W,
  getCaiMascotFrameRects,
} from '../../lib/caiMascotSprite';

export interface CaiMascotSvgNodeProps {
  color?: CaiMascotColor;
  anim?: CaiMascotAnim;
  /** true (mặc định): tự chạy animation loop. false: đứng yên ở frameIndex truyền vào. */
  animate?: boolean;
  frameIndex?: number;
  scale?: number;
  cx?: number;
  topY?: number;
  flip?: boolean;
  className?: string;
}

/** cAI mascot (brand) vẽ dưới dạng <rect> SVG để nhúng trực tiếp vào canvas SVG của diagram. */
export const CaiMascotSvgNode: React.FC<CaiMascotSvgNodeProps> = ({
  color = 'red',
  anim = 'idle',
  animate = true,
  frameIndex = 0,
  scale = 4,
  cx = 0,
  topY = 0,
  flip = false,
  className = '',
}) => {
  const [liveFrame, setLiveFrame] = useState(0);

  useEffect(() => {
    if (!animate) return;
    const def = MASCOT_ANIMS[anim];
    let i = 0;
    let elapsed = 0;
    let last = performance.now();
    let raf = 0;
    let stopped = false;

    const tick = (now: number) => {
      if (stopped) return;
      elapsed += (now - last) / 1000;
      last = now;
      if (elapsed >= 1 / def.fps) {
        elapsed = 0;
        if (i < def.frames.length - 1) i += 1;
        else if (def.loop) i = 0;
        setLiveFrame(i);
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);

    return () => {
      stopped = true;
      cancelAnimationFrame(raf);
    };
  }, [animate, anim]);

  const palette = MASCOT_COLORS[color] as unknown as Record<string, string>;
  const rects = getCaiMascotFrameRects(anim, animate ? liveFrame : frameIndex);
  const leftX = cx - (MASCOT_FRAME_W / 2) * scale;

  return (
    <g
      className={className}
      transform={`translate(${leftX}, ${topY}) scale(${scale})`}
      shapeRendering="crispEdges"
    >
      {rects.map((r, idx) => {
        const rx = flip ? MASCOT_FRAME_W - r.x - r.w : r.x;
        return <rect key={idx} x={rx} y={r.y} width={r.w} height={r.h} fill={palette[r.key]} />;
      })}
    </g>
  );
};
