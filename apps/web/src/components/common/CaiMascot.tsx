import React, { useEffect, useRef } from 'react';
import {
  CaiMascotAnim,
  CaiMascotColor,
  MASCOT_ANIMS,
  MASCOT_FRAME_H,
  MASCOT_FRAME_W,
  drawCaiMascotFrame,
} from '../../lib/caiMascotSprite';

export interface CaiMascotProps {
  color?: CaiMascotColor;
  anim?: CaiMascotAnim;
  scale?: number;
  flip?: boolean;
  className?: string;
  /** Gọi khi animation không lặp (vd. jump) chạy xong frame cuối. */
  onAnimEnd?: () => void;
}

const REDUCED_MOTION_QUERY = '(prefers-reduced-motion: reduce)';

/** Người dùng bật "giảm chuyển động" ở hệ điều hành: mascot đứng yên (chỉ để trang trí). */
function usePrefersReducedMotion(): boolean {
  const [reduced, setReduced] = React.useState(() =>
    typeof window !== 'undefined' && typeof window.matchMedia === 'function' && window.matchMedia(REDUCED_MOTION_QUERY).matches);
  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return;
    const media = window.matchMedia(REDUCED_MOTION_QUERY);
    const update = () => setReduced(media.matches);
    media.addEventListener('change', update);
    return () => media.removeEventListener('change', update);
  }, []);
  return reduced;
}

/** cAI mascot pixel-art, vẽ trực tiếp bằng canvas — xem apps/web/src/lib/caiMascotSprite.ts. Giảm chuyển động: vẽ một
 * frame đứng yên, không chạy animation. */
export const CaiMascot: React.FC<CaiMascotProps> = ({
  color = 'red',
  anim = 'idle',
  scale = 4,
  flip = false,
  className = '',
  onAnimEnd,
}) => {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const onAnimEndRef = useRef(onAnimEnd);
  onAnimEndRef.current = onAnimEnd;
  const reducedMotion = usePrefersReducedMotion();

  useEffect(() => {
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext('2d');
    if (!canvas || !ctx) return;
    if (reducedMotion) {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      drawCaiMascotFrame(ctx, color, 'idle', 0, 0, 0, scale, flip);
      return;
    }

    let frameIndex = 0;
    let elapsed = 0;
    let last = performance.now();
    let raf = 0;
    let stopped = false;

    const tick = (now: number) => {
      if (stopped) return;
      const def = MASCOT_ANIMS[anim];
      elapsed += (now - last) / 1000;
      last = now;
      if (elapsed >= 1 / def.fps) {
        elapsed = 0;
        if (frameIndex < def.frames.length - 1) frameIndex += 1;
        else if (def.loop) frameIndex = 0;
        else onAnimEndRef.current?.();
      }
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      drawCaiMascotFrame(ctx, color, anim, frameIndex, 0, 0, scale, flip);
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);

    return () => {
      stopped = true;
      cancelAnimationFrame(raf);
    };
  }, [color, anim, scale, flip, reducedMotion]);

  return (
    <canvas
      ref={canvasRef}
      width={MASCOT_FRAME_W * scale}
      height={MASCOT_FRAME_H * scale}
      className={className}
      style={{ imageRendering: 'pixelated' }}
    />
  );
};
