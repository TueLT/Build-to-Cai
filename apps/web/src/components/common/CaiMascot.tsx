import React, { useEffect, useRef } from 'react';
import {
  CaiMascotAnim,
  CaiMascotColor,
  MASCOT_ANIMS,
  MASCOT_FRAME_H,
  MASCOT_FRAME_W,
  drawCaiMascotFrame,
  getCaiMascotFrameCanvas,
} from '../../lib/caiMascotSprite';
import { subscribeFrames, useInView, usePrefersReducedMotion } from '../../lib/motion';

export interface CaiMascotProps {
  color?: CaiMascotColor;
  anim?: CaiMascotAnim;
  scale?: number;
  flip?: boolean;
  className?: string;
  /** Gọi khi animation không lặp (vd. jump) chạy xong frame cuối. */
  onAnimEnd?: () => void;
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
  // Khuất khỏi vùng nhìn (sidebar cuộn, trang khác che) thì dừng hẳn, không vẽ.
  const inView = useInView(canvasRef);

  useEffect(() => {
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext('2d');
    if (!canvas || !ctx) return;
    const draw = (animName: CaiMascotAnim, frameIndex: number) => {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      const frame = getCaiMascotFrameCanvas(color, animName, frameIndex, scale, flip);
      if (frame) ctx.drawImage(frame, 0, 0);
      else drawCaiMascotFrame(ctx, color, animName, frameIndex, 0, 0, scale, flip);
    };
    if (reducedMotion) {
      draw('idle', 0);
      return;
    }
    const def = MASCOT_ANIMS[anim];
    let frameIndex = 0;
    let last = performance.now();
    let elapsed = 0;
    let ended = false;
    draw(anim, frameIndex);
    if (!inView) return;
    // Một vòng rAF chung cho mọi mascot; chỉ vẽ lại khi sang frame mới (sprite 6–10 fps, không phải 60 lần/giây).
    return subscribeFrames((now) => {
      elapsed += (now - last) / 1000;
      last = now;
      if (ended || elapsed < 1 / def.fps) return;
      elapsed = 0;
      if (frameIndex < def.frames.length - 1) frameIndex += 1;
      else if (def.loop) frameIndex = 0;
      else { ended = true; onAnimEndRef.current?.(); return; }
      draw(anim, frameIndex);
    });
  }, [color, anim, scale, flip, reducedMotion, inView]);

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
