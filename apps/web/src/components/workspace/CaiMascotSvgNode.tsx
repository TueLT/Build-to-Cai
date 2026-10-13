import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  CaiMascotAnim,
  CaiMascotColor,
  MASCOT_ANIMS,
  MASCOT_COLORS,
  MASCOT_FRAME_W,
  MASCOT_FRAME_H,
  getCaiMascotFrameRects,
  getCaiMascotFrameUrl,
} from '../../lib/caiMascotSprite';
import { subscribeFrames, useInView, usePrefersReducedMotion } from '../../lib/motion';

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
  const groupRef = useRef<SVGGElement>(null);
  const reducedMotion = usePrefersReducedMotion();
  const inView = useInView(groupRef);
  const running = animate && !reducedMotion && inView;

  useEffect(() => {
    if (!running) return;
    const def = MASCOT_ANIMS[anim];
    let i = 0;
    let elapsed = 0;
    let last = performance.now();
    // Vòng rAF chung (lib/motion); chỉ setState khi sang frame mới.
    return subscribeFrames((now) => {
      elapsed += (now - last) / 1000;
      last = now;
      if (elapsed < 1 / def.fps) return;
      elapsed = 0;
      if (i < def.frames.length - 1) i += 1;
      else if (def.loop) i = 0;
      else return;
      setLiveFrame(i);
    });
  }, [running, anim]);

  const palette = MASCOT_COLORS[color] as unknown as Record<string, string>;
  const shownFrame = animate && !reducedMotion ? liveFrame : frameIndex;
  // Một <image> (frame vẽ sẵn, pixelated) thay ~130 <rect>: đổi frame chỉ đổi `href`. Không có canvas thì vẽ bằng <rect>.
  const frameUrl = getCaiMascotFrameUrl(color, anim, shownFrame, flip);
  const rectNodes = useMemo(() => (frameUrl ? null : getCaiMascotFrameRects(anim, shownFrame).map((r, idx) => {
    const rx = flip ? MASCOT_FRAME_W - r.x - r.w : r.x;
    return <rect key={idx} x={rx} y={r.y} width={r.w} height={r.h} fill={palette[r.key]} />;
  })), [frameUrl, anim, shownFrame, flip, palette]);
  const leftX = cx - (MASCOT_FRAME_W / 2) * scale;

  return (
    <g
      ref={groupRef}
      className={className}
      transform={`translate(${leftX}, ${topY}) scale(${scale})`}
      shapeRendering="crispEdges"
    >
      {frameUrl
        ? <image href={frameUrl} width={MASCOT_FRAME_W} height={MASCOT_FRAME_H} style={{ imageRendering: 'pixelated' }} />
        : rectNodes}
    </g>
  );
};
