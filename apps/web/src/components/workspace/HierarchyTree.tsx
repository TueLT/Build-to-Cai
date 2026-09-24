import React, { useEffect, useMemo, useState } from 'react';
import { Agent, TaskItem } from '../../types/cai-workspace';

interface HierarchyTreeProps {
  agents: Agent[];
  tasks: TaskItem[];
  selectedAgentId: string | null;
  onSelectAgent: (id: string) => void;
}

const NODE_W = 196;
const NODE_H = 86;
const GAP_X = 24;
const GAP_Y = 30;
const PAD = 20;

interface LayoutResult {
  positions: Record<string, { x: number; y: number }>;
  width: number;
  height: number;
  byParent: Map<string | null, Agent[]>;
}

function computeLayout(agents: Agent[], collapsed: Set<string>): LayoutResult {
  const byParent = new Map<string | null, Agent[]>();
  agents.forEach((agent) => {
    const key = agent.parent ?? null;
    const siblings = byParent.get(key) ?? [];
    siblings.push(agent);
    byParent.set(key, siblings);
  });

  const positions: Record<string, { x: number; y: number }> = {};
  let nextSlot = 0;

  const place = (agent: Agent, depth: number): number => {
    const children = collapsed.has(agent.id) ? [] : byParent.get(agent.id) ?? [];

    let x: number;
    if (children.length === 0) {
      x = PAD + nextSlot * (NODE_W + GAP_X);
      nextSlot += 1;
    } else {
      const childXs = children.map((child) => place(child, depth + 1));
      x = (childXs[0] + childXs[childXs.length - 1]) / 2;
    }

    const y = PAD + depth * (NODE_H + GAP_Y);
    positions[agent.id] = { x, y };
    return x;
  };

  const roots = byParent.get(null) ?? [];
  roots.forEach((root) => place(root, 0));

  let maxX = 0;
  let maxY = 0;
  Object.values(positions).forEach((pos) => {
    maxX = Math.max(maxX, pos.x);
    maxY = Math.max(maxY, pos.y);
  });

  return {
    positions,
    width: maxX + NODE_W + PAD,
    height: maxY + NODE_H + PAD,
    byParent,
  };
}

export const HierarchyTree: React.FC<HierarchyTreeProps> = ({
  agents,
  tasks,
  selectedAgentId,
  onSelectAgent,
}) => {
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());

  const { positions, width, height, byParent } = useMemo(
    () => computeLayout(agents, collapsed),
    [agents, collapsed]
  );

  // Nếu agent đang chọn bị ẩn do một tổ tiên bị thu gọn (chọn từ nơi khác, vd. AgentsView), tự
  // động mở các tổ tiên đó ra để node vẫn hiện được trong cây.
  useEffect(() => {
    if (!selectedAgentId) return;
    const agentById = new Map(agents.map((a) => [a.id, a]));
    const ancestors: string[] = [];
    let current = agentById.get(selectedAgentId);
    while (current?.parent) {
      ancestors.push(current.parent);
      current = agentById.get(current.parent);
    }
    if (ancestors.length === 0) return;

    setCollapsed((prev) => {
      if (!ancestors.some((id) => prev.has(id))) return prev;
      const next = new Set(prev);
      ancestors.forEach((id) => next.delete(id));
      return next;
    });
  }, [selectedAgentId, agents]);

  const toggle = (id: string) => {
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (next.has(id)) {
        next.delete(id);
      } else {
        next.add(id);
      }
      return next;
    });
  };

  // Calculate SVG connector paths (orthogonal Manhattan routing); chỉ vẽ cho các cạnh có cả hai
  // đầu đang được render (nhánh bị thu gọn thì con không có trong `positions`).
  const edges = agents
    .filter((a) => a.parent && positions[a.parent] && positions[a.id])
    .map((child) => {
      const parentPos = positions[child.parent!];
      const childPos = positions[child.id];
      const x1 = parentPos.x + NODE_W / 2;
      const y1 = parentPos.y + NODE_H;
      const x2 = childPos.x + NODE_W / 2;
      const y2 = childPos.y;
      const midY = (y1 + y2) / 2;
      return {
        id: `${child.parent}->${child.id}`,
        d: `M ${x1} ${y1} V ${midY} H ${x2} V ${y2}`,
      };
    });

  return (
    <section className="hierarchy-panel" aria-label="Agent hierarchy tree">
      <div className="canvas-scroll">
        <div className="tree" style={{ width: `${width}px`, height: `${height}px` }}>
          {/* SVG Connection Lines */}
          <svg className="tree-svg" width={width} height={height}>
            {edges.map((e) => (
              <path key={e.id} d={e.d} />
            ))}
          </svg>

          {/* Agent Nodes */}
          {agents
            .filter((agent) => positions[agent.id])
            .map((agent) => {
              const pos = positions[agent.id];
              const isSelected = selectedAgentId === agent.id;
              const currentTask = tasks.find((t) => t.agent === agent.id && t.status !== 'done');
              const children = byParent.get(agent.id) ?? [];
              const hasChildren = children.length > 0;
              const isCollapsed = collapsed.has(agent.id);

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
                <React.Fragment key={agent.id}>
                  <button
                    type="button"
                    onClick={() => onSelectAgent(agent.id)}
                    className={`agent-node ${isSelected ? 'selected' : ''}`}
                    style={{ left: `${pos.x}px`, top: `${pos.y}px` }}
                  >
                    <div className="flex items-center gap-2.5">
                      <div
                        className={`w-8 h-8 rounded-lg flex items-center justify-center font-bold text-xs ${avatarBg}`}
                      >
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

                    <div className="flex items-center text-[11px] text-[var(--muted-foreground)] pt-1 border-t border-[var(--border)]/60">
                      <span className="truncate max-w-[120px]">
                        {currentTask ? currentTask.title : 'Idle'}
                      </span>
                    </div>
                  </button>

                  {hasChildren && (
                    <button
                      type="button"
                      className="branch-toggle"
                      style={{
                        left: `${pos.x + NODE_W / 2 - 10}px`,
                        top: `${pos.y + NODE_H - 10}px`,
                      }}
                      aria-label={isCollapsed ? 'Mở rộng nhánh' : 'Thu gọn nhánh'}
                      onClick={() => toggle(agent.id)}
                    >
                      {isCollapsed ? `+${children.length}` : '−'}
                    </button>
                  )}
                </React.Fragment>
              );
            })}
        </div>
      </div>
    </section>
  );
};
