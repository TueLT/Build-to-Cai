import React from 'react';
import { MASCOT_ANIMS, MASCOT_COLORS, getCaiMascotFrameRects, type CaiMascotColor } from '../../lib/caiMascotSprite';
import type { AgentOption } from '../../api/useDirectory';
import { agentMascotColor } from './MultiAgentArchitectureDiagram';

/** Các frame "idle" của mascot; vẽ một lần, dùng chung cho mọi avatar. */
const IDLE_FRAMES = MASCOT_ANIMS.idle.frames.map((_, index) => getCaiMascotFrameRects('idle', index));
const IDLE_FRAME_MS = 1000 / MASCOT_ANIMS.idle.fps;

/**
 * Một nhịp chung cho mọi avatar đang chạy (thay vì mỗi avatar một canvas/rAF): một setInterval duy nhất, chỉ chạy khi có
 * avatar đang xem và tab đang hiện. Giảm chuyển động (`prefers-reduced-motion`) thì không chạy.
 */
let tick = 0;
let timer: number | null = null;
const listeners = new Set<() => void>();
const reducedMotion = () => typeof window.matchMedia === 'function'
  && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
function startTicker() {
  if (timer !== null || document.hidden) return;
  timer = window.setInterval(() => { tick += 1; listeners.forEach((listener) => listener()); }, IDLE_FRAME_MS);
}
function stopTicker() {
  if (timer !== null) { window.clearInterval(timer); timer = null; }
}
if (typeof document !== 'undefined') {
  document.addEventListener('visibilitychange', () => (document.hidden ? stopTicker() : listeners.size && startTicker()));
}
function subscribeTicker(listener: () => void) {
  listeners.add(listener);
  startTicker();
  return () => { listeners.delete(listener); if (!listeners.size) stopTicker(); };
}
const noopSubscribe = () => () => {};
const frameIndex = () => tick % IDLE_FRAMES.length;
const stillFrame = () => 0;

/** Chỉ số frame idle hiện tại của nhịp chung; `animated = false` hoặc giảm chuyển động thì đứng ở frame đầu. */
function useIdleFrame(animated: boolean): number {
  const live = animated && !reducedMotion();
  return React.useSyncExternalStore(live ? subscribeTicker : noopSubscribe, live ? frameIndex : stillFrame, stillFrame);
}

/**
 * Avatar agent trong hội thoại: mascot cAI (SVG) theo màu của agent. `animated`: chạy hoạt ảnh "idle" (thở, chớp mắt) theo
 * nhịp chung; mặc định đứng yên. Chỉ để trang trí — tên agent luôn đi kèm bằng chữ ngay cạnh.
 */
export function AgentAvatar({ color, size = 20, className = '', animated = false }: {
  color: CaiMascotColor; size?: number; className?: string; animated?: boolean;
}) {
  const palette = MASCOT_COLORS[color] as unknown as Record<string, string>;
  const frame = useIdleFrame(animated);
  return (
    <svg viewBox="2 0 16 14" width={size} height={Math.round((size * 14) / 16)} shapeRendering="crispEdges"
      aria-hidden="true" className={`block flex-none ${className}`}>
      {IDLE_FRAMES[frame].map((rect, index) => (
        <rect key={index} x={rect.x} y={rect.y} width={rect.w} height={rect.h} fill={palette[rect.key]} />
      ))}
    </svg>
  );
}

/** Màu mascot theo agent: cùng thứ tự danh bạ agent như Sidebar, để một agent có một màu ở mọi nơi. */
const AgentColorContext = React.createContext<(agentRef: string) => CaiMascotColor>(() => agentMascotColor(0));

export function AgentColorProvider({ agents, children }: { agents: AgentOption[]; children: React.ReactNode }) {
  const colorOf = React.useCallback(
    (agentRef: string) => agentMascotColor(Math.max(0, agents.findIndex((agent) => agent.agent_id === agentRef))),
    [agents],
  );
  return <AgentColorContext.Provider value={colorOf}>{children}</AgentColorContext.Provider>;
}

export function useAgentColor(): (agentRef: string) => CaiMascotColor {
  return React.useContext(AgentColorContext);
}

/** Avatar của một agent theo ref (màu lấy từ `AgentColorProvider`). */
export function AgentRefAvatar({ agentRef, size, className, animated }: {
  agentRef: string; size?: number; className?: string; animated?: boolean;
}) {
  const colorOf = useAgentColor();
  return <AgentAvatar color={colorOf(agentRef)} size={size} className={className} animated={animated} />;
}
