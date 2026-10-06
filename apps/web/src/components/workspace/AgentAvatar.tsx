import { MASCOT_COLORS, getCaiMascotFrameRects, type CaiMascotColor } from '../../lib/caiMascotSprite';
import { agentMascotColor } from './MultiAgentArchitectureDiagram';

/** Khung đứng yên đầu tiên của mascot; vẽ một lần, dùng chung cho mọi avatar. */
const IDLE_RECTS = getCaiMascotFrameRects('idle', 0);

/**
 * Avatar agent trong hội thoại: mascot cAI tĩnh (SVG, không canvas/animation) theo màu của agent. Chỉ để trang trí —
 * tên agent luôn đi kèm bằng chữ ngay cạnh.
 */
export function AgentAvatar({ color, size = 20, className = '' }: { color: CaiMascotColor; size?: number; className?: string }) {
  const palette = MASCOT_COLORS[color] as unknown as Record<string, string>;
  return (
    <svg viewBox="2 0 16 14" width={size} height={Math.round((size * 14) / 16)} shapeRendering="crispEdges"
      aria-hidden="true" className={`block flex-none ${className}`}>
      {IDLE_RECTS.map((rect, index) => (
        <rect key={index} x={rect.x} y={rect.y} width={rect.w} height={rect.h} fill={palette[rect.key]} />
      ))}
    </svg>
  );
}

/** Avatar của một agent theo ref (`agent:<id>` hoặc `<id>`); màu theo `agent_id`, giống Sidebar và sơ đồ. */
export function AgentRefAvatar({ agentRef, size, className }: { agentRef: string; size?: number; className?: string }) {
  return <AgentAvatar color={agentMascotColor(agentRef.replace(/^agent:/, ''))} size={size} className={className} />;
}
