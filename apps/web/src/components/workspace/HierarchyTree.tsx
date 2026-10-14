import React, { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';

/** Một nút của cây: member (người hoặc agent) với cha theo tuyến báo cáo. */
export interface HierarchyNode {
  id: string;
  name: string;
  subtitle: string;
  /** ID nút cha; null (hoặc cha không có trong danh sách) là gốc. */
  parent: string | null;
  kind: 'user' | 'agent';
  /** Dòng chú thích dưới cùng của nút (vd role, khả dụng). */
  footer?: string;
  muted?: boolean;
}

interface HierarchyTreeProps {
  nodes: HierarchyNode[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  ariaLabel?: string;
  /** Avatar riêng cho nút (vd avatar người/mascot agent giống danh bạ); không có thì dùng chữ đầu tên. */
  renderAvatar?: (node: HierarchyNode) => React.ReactNode;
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
  byParent: Map<string | null, HierarchyNode[]>;
}

function parentOf(node: HierarchyNode, ids: Set<string>): string | null {
  return node.parent && ids.has(node.parent) && node.parent !== node.id ? node.parent : null;
}

function computeLayout(nodes: HierarchyNode[], collapsed: Set<string>): LayoutResult {
  const ids = new Set(nodes.map((node) => node.id));
  const byParent = new Map<string | null, HierarchyNode[]>();
  nodes.forEach((node) => {
    const key = parentOf(node, ids);
    const siblings = byParent.get(key) ?? [];
    siblings.push(node);
    byParent.set(key, siblings);
  });

  const positions: Record<string, { x: number; y: number }> = {};
  let nextSlot = 0;
  const placed = new Set<string>();

  const place = (node: HierarchyNode, depth: number): number => {
    placed.add(node.id);
    // Chặn vòng tuyến báo cáo (dữ liệu hỏng): nút đã đặt không đặt lại.
    const children = collapsed.has(node.id) ? [] : (byParent.get(node.id) ?? []).filter((child) => !placed.has(child.id));

    let x: number;
    if (children.length === 0) {
      x = PAD + nextSlot * (NODE_W + GAP_X);
      nextSlot += 1;
    } else {
      const childXs = children.map((child) => place(child, depth + 1));
      x = (childXs[0] + childXs[childXs.length - 1]) / 2;
    }

    positions[node.id] = { x, y: PAD + depth * (NODE_H + GAP_Y) };
    return x;
  };

  (byParent.get(null) ?? []).forEach((root) => place(root, 0));

  let maxX = 0;
  let maxY = 0;
  Object.values(positions).forEach((pos) => {
    maxX = Math.max(maxX, pos.x);
    maxY = Math.max(maxY, pos.y);
  });

  return { positions, width: maxX + NODE_W + PAD, height: maxY + NODE_H + PAD, byParent };
}

/** Sơ đồ tổ chức theo tuyến báo cáo; nhánh thu gọn/mở rộng được. */
export const HierarchyTree: React.FC<HierarchyTreeProps> = ({ nodes, selectedId, onSelect, ariaLabel, renderAvatar }) => {
  const { t } = useTranslation();
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());

  const { positions, width, height, byParent } = useMemo(() => computeLayout(nodes, collapsed), [nodes, collapsed]);

  // Nút đang chọn bị ẩn do một tổ tiên bị thu gọn: mở các tổ tiên đó ra.
  useEffect(() => {
    if (!selectedId) return;
    const byId = new Map(nodes.map((node) => [node.id, node]));
    const ancestors: string[] = [];
    let current = byId.get(selectedId);
    const seen = new Set<string>();
    while (current?.parent && !seen.has(current.parent)) {
      seen.add(current.parent);
      ancestors.push(current.parent);
      current = byId.get(current.parent);
    }
    if (ancestors.length === 0) return;
    setCollapsed((prev) => {
      if (!ancestors.some((id) => prev.has(id))) return prev;
      const next = new Set(prev);
      ancestors.forEach((id) => next.delete(id));
      return next;
    });
  }, [selectedId, nodes]);

  const toggle = (id: string) => {
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const edges = nodes
    .filter((node) => node.parent && positions[node.parent] && positions[node.id] && node.parent !== node.id)
    .map((child) => {
      const parentPos = positions[child.parent!];
      const childPos = positions[child.id];
      const x1 = parentPos.x + NODE_W / 2;
      const y1 = parentPos.y + NODE_H;
      const x2 = childPos.x + NODE_W / 2;
      const y2 = childPos.y;
      const midY = (y1 + y2) / 2;
      return { id: `${child.parent}->${child.id}`, d: `M ${x1} ${y1} V ${midY} H ${x2} V ${y2}` };
    });

  return (
    <section className="hierarchy-panel" aria-label={ariaLabel ?? t('hierarchy.orgChart')}>
      <div className="canvas-scroll">
        <div className="tree" style={{ width: `${width}px`, height: `${height}px` }}>
          <svg className="tree-svg" width={width} height={height} aria-hidden="true">
            {edges.map((edge) => <path key={edge.id} d={edge.d} />)}
          </svg>

          {nodes
            .filter((node) => positions[node.id])
            .map((node) => {
              const pos = positions[node.id];
              const children = byParent.get(node.id) ?? [];
              const isCollapsed = collapsed.has(node.id);
              const avatarBg = node.kind === 'agent'
                ? 'bg-[var(--purple-soft)] text-[var(--purple)]'
                : 'bg-[var(--info-soft)] text-[var(--info)]';
              return (
                <React.Fragment key={node.id}>
                  <button
                    type="button"
                    onClick={() => onSelect(node.id)}
                    className={`agent-node ${selectedId === node.id ? 'selected' : ''} ${node.muted ? 'opacity-60' : ''}`}
                    style={{ left: `${pos.x}px`, top: `${pos.y}px` }}
                    aria-pressed={selectedId === node.id}
                  >
                    <div className="flex items-center gap-2.5">
                      {renderAvatar ? renderAvatar(node) : (
                        <div className={`w-8 h-8 rounded-lg flex items-center justify-center font-bold text-xs ${avatarBg}`}>
                          {node.name.slice(0, 2).toUpperCase()}
                        </div>
                      )}
                      <div className="text-left min-w-0">
                        <strong className="block text-xs font-semibold leading-tight truncate">{node.name}</strong>
                        <span className="text-xs text-[var(--muted-foreground)] truncate block leading-tight">
                          {node.subtitle}
                        </span>
                      </div>
                    </div>
                    <div className="flex items-center text-xs text-[var(--muted-foreground)] pt-1 border-t border-[var(--border)]/60">
                      <span className="truncate max-w-[170px]">{node.footer ?? ''}</span>
                    </div>
                  </button>

                  {children.length > 0 && (
                    <button
                      type="button"
                      className="branch-toggle"
                      style={{ left: `${pos.x + NODE_W / 2 - 10}px`, top: `${pos.y + NODE_H - 10}px` }}
                      aria-label={t(isCollapsed ? 'hierarchy.expandBranch' : 'hierarchy.collapseBranch', { name: node.name })}
                      onClick={() => toggle(node.id)}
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
