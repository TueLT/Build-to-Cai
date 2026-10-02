import React from 'react';
import { MASCOT_COLORS, getCaiMascotFrameRects, type CaiMascotColor } from '../../lib/caiMascotSprite';
import type { AgentOption } from '../../api/useDirectory';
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
export function AgentRefAvatar({ agentRef, size, className }: { agentRef: string; size?: number; className?: string }) {
  const colorOf = useAgentColor();
  return <AgentAvatar color={colorOf(agentRef)} size={size} className={className} />;
}
