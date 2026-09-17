import React from 'react';
import { Agent, TaskItem } from '../../types/cai-workspace';
import { MorphIcon } from '../common/MorphIcon';
import { Network, ExternalLink } from 'lucide';

interface HierarchyTreeProps {
  agents: Agent[];
  tasks: TaskItem[];
  selectedAgentId: string | null;
  onSelectAgent: (id: string) => void;
  onOpenStudio?: () => void;
}

export const HierarchyTree: React.FC<HierarchyTreeProps> = ({
  agents,
  tasks,
  selectedAgentId,
  onSelectAgent,
  onOpenStudio,
}) => {
  // Preset layout coordinates mirroring the executive tree in cai-workspace.html
  const nodePositions: Record<string, { x: number; y: number }> = {
    nova: { x: 280, y: 20 },
    atlas: { x: 70, y: 136 },
    sage: { x: 280, y: 136 },
    quill: { x: 490, y: 136 },
    scout: { x: 70, y: 252 },
    echo: { x: 490, y: 252 },
  };

  const canvasWidth = 760;
  const canvasHeight = 360;
  const nodeW = 196;
  const nodeH = 86;

  // Calculate SVG connector paths (orthogonal Manhattan routing)
  const edges = agents
    .filter((a) => a.parent && nodePositions[a.parent] && nodePositions[a.id])
    .map((child) => {
      const parentPos = nodePositions[child.parent!];
      const childPos = nodePositions[child.id];
      const x1 = parentPos.x + nodeW / 2;
      const y1 = parentPos.y + nodeH;
      const x2 = childPos.x + nodeW / 2;
      const y2 = childPos.y;
      const midY = (y1 + y2) / 2;
      return {
        id: `${child.parent}->${child.id}`,
        d: `M ${x1} ${y1} V ${midY} H ${x2} V ${y2}`,
      };
    });

  return (
    <section className="hierarchy-panel" aria-label="Agent hierarchy tree">
      <div className="canvas-toolbar">
        <div className="flex items-center gap-2">
          <MorphIcon icon={Network} size={16} className="text-[var(--muted-foreground)]" />
          <span className="text-sm font-semibold text-[var(--foreground)]">Multi-Agent Structure</span>
          <span className="badge">{agents.length} active agents</span>
        </div>
        {onOpenStudio && (
          <button
            type="button"
            onClick={onOpenStudio}
            className="btn ghost text-xs flex items-center gap-1.5"
          >
            <span>Open Studio</span>
            <MorphIcon icon={ExternalLink} size={14} />
          </button>
        )}
      </div>

      <div className="canvas-scroll">
        <div
          className="tree"
          style={{ width: `${canvasWidth}px`, height: `${canvasHeight}px` }}
        >
          {/* SVG Connection Lines */}
          <svg className="tree-svg" width={canvasWidth} height={canvasHeight}>
            {edges.map((e) => (
              <path key={e.id} d={e.d} />
            ))}
          </svg>

          {/* Agent Nodes */}
          {agents.map((agent) => {
            const pos = nodePositions[agent.id] || { x: 0, y: 0 };
            const isSelected = selectedAgentId === agent.id;
            const currentTask = tasks.find((t) => t.agent === agent.id && t.status !== 'done');

            const avatarBg =
              agent.color === 'blue'
                ? 'bg-[var(--blue-soft)] text-[var(--blue)]'
                : agent.color === 'green'
                ? 'bg-[var(--green-soft)] text-[var(--green)]'
                : agent.color === 'purple'
                ? 'bg-[var(--purple-soft)] text-[var(--purple)]'
                : agent.color === 'amber'
                ? 'bg-[var(--amber-soft)] text-[var(--amber)]'
                : 'bg-zinc-800 text-white dark:bg-zinc-100 dark:text-zinc-900';

            return (
              <button
                key={agent.id}
                type="button"
                onClick={() => onSelectAgent(agent.id)}
                className={`agent-node ${isSelected ? 'selected' : ''}`}
                style={{ left: `${pos.x}px`, top: `${pos.y}px` }}
              >
                <div className="flex items-center gap-2.5">
                  <div className={`w-8 h-8 rounded-lg flex items-center justify-center font-bold text-xs ${avatarBg}`}>
                    {agent.name.slice(0, 2).toUpperCase()}
                  </div>
                  <div className="text-left min-w-0">
                    <strong className="block text-xs font-semibold leading-tight truncate">
                      {agent.name}
                    </strong>
                    <span className="text-[11px] text-[var(--muted-foreground)] truncate block leading-tight">
                      {agent.role}
                    </span>
                  </div>
                </div>

                <div className="flex items-center justify-between text-[11px] text-[var(--muted-foreground)] pt-1 border-t border-[var(--border)]/60">
                  <span className="truncate max-w-[120px]">
                    {currentTask ? currentTask.title : 'Idle'}
                  </span>
                  <span className={`status ${agent.status}`}>
                    <span className="dot" />
                    <span className="capitalize">{agent.status}</span>
                  </span>
                </div>
              </button>
            );
          })}
        </div>
      </div>
    </section>
  );
};
