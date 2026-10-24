import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { CaiMascotAnim, CaiMascotColor, MASCOT_FRAME_H, MASCOT_FRAME_W } from '../../lib/caiMascotSprite';
import { usePrefersReducedMotion } from '../../lib/motion';
import { CaiMascotSvgNode } from './CaiMascotSvgNode';

export type DiagramAgentStatus = 'idle' | 'waiting' | 'working';

/** Agent thật để vẽ sơ đồ; `parentId` là coordinator giao việc cho agent này (null: gốc). */
export interface DiagramAgent {
  id: string;
  name: string;
  role: string;
  parentId: string | null;
  status?: DiagramAgentStatus;
  /** Màu mascot riêng của agent; trạng thái hiện bằng chấm tròn cạnh tên. */
  color?: CaiMascotColor;
}

export interface MultiAgentArchitectureDiagramProps {
  onSelectAgent?: (id: string) => void;
  selectedAgentId?: string | null;
  className?: string;
  /** Agent để vẽ cây (tự dàn layout). */
  agents: DiagramAgent[];
}

// Dùng biến CSS theme của app (xem [data-theme="dark"] trong styles.css) thay vì mã màu cố định,
// để canvas tự đổi sáng/tối theo light/dark mode — cùng cách HierarchyTree.tsx đang làm với
// var(--connector) cho đường nối.
const colors = {
  primaryCircuit: 'var(--connector)',
  secondaryCircuit: 'var(--connector)',
  junctionCenter: 'var(--selected)',
  selectionStroke: 'var(--selected)',
  selectionFill: 'var(--selected)',
  selectionOpacity: 0.16,
  gridLine: 'var(--border)',
  gridDot: 'var(--border)',
  nodeShadow: 'var(--foreground)',
  nodeShadowOpacity: 0.18,
  roleLabel: 'var(--muted-foreground)',
  ambientParticle: 'var(--connector)',
};

/** defs của sơ đồ (một sơ đồ mỗi trang nên id không trùng). */
function DiagramDefs() {
  return (
    <defs>
      {/* Lưới chấm mạch điện tử rất mờ phủ nền, tránh cảm giác trống trải quanh mascot */}
      <pattern id="circuitGridPattern" width="60" height="60" patternUnits="userSpaceOnUse">
        <path
          d="M 30 0 L 30 60 M 0 30 L 60 30"
          stroke={colors.gridLine}
          strokeOpacity="0.5"
          strokeWidth="1"
          fill="none"
        />
        <circle cx="30" cy="30" r="1.4" fill={colors.gridDot} fillOpacity="0.6" />
      </pattern>

      {/* Quầng bóng đổ dưới chân mỗi mascot, neo mascot xuống nền thay vì lơ lửng */}
      <radialGradient id="nodeShadowGradient" cx="50%" cy="50%" r="50%">
        <stop offset="0%" stopColor={colors.nodeShadow} stopOpacity={colors.nodeShadowOpacity} />
        <stop offset="100%" stopColor={colors.nodeShadow} stopOpacity="0" />
      </radialGradient>
    </defs>
  );
}

/** Sơ đồ agent theo dữ liệu thật (tự dàn layout, kéo thả được). Trước đây còn nhánh "sơ đồ mô phỏng 1-3-6" vẽ cứng khi không
 * có `agents`; nơi dùng duy nhất (WorkspaceView) luôn truyền `agents` nên nhánh đó đã bỏ. */
export const MultiAgentArchitectureDiagram: React.FC<MultiAgentArchitectureDiagramProps> = ({
  onSelectAgent,
  selectedAgentId,
  className = '',
  agents,
}) => (
  <RegistryDiagram agents={agents} selectedAgentId={selectedAgentId ?? null} onSelectAgent={onSelectAgent} className={className} />
);

/** Trạng thái hiển thị bằng chấm tròn cạnh tên; mascot giữ màu riêng của từng agent. */
export const AGENT_STATUS_VIEW: Record<DiagramAgentStatus, { anim: CaiMascotAnim; labelKey: string; dot: string }> = {
  idle: { anim: 'idle', labelKey: 'workspace.hierarchy.status.idle', dot: 'var(--muted-foreground)' },
  waiting: { anim: 'wave', labelKey: 'workspace.hierarchy.status.waiting', dot: 'var(--amber)' },
  working: { anim: 'walk', labelKey: 'workspace.hierarchy.status.working', dot: 'var(--green)' },
};

export { agentMascotColor } from '../../lib/agentMascotColor';

// Đơn vị vẽ = px thật: canvas lấy đúng bề rộng khung (ResizeObserver) nên mascot/chữ không bị phóng to.
const MIN_CANVAS_W = 480;
const SIDE_PADDING = 60;
const TOP = 44;
const LEVEL_GAP = 132;
const BOTTOM_PADDING = 64;
const LABEL_FONT = 13;
const SELECTION_MARGIN = 10;
const MAX_SLOT_W = 170;
const MAX_TOP = 520;
const KEY_STEP = 12;
const DRAG_THRESHOLD = 4;
// v3: toạ độ theo px thật của khung (các bản trước dùng canvas phóng to theo viewBox).
const POSITIONS_KEY = 'cai.agentDiagram.positions.v3';
const scaleForDepth = (depth: number) => [2.4, 2.2, 2][Math.min(depth, 2)];
const truncate = (text: string, max: number) => (text.length > max ? `${text.slice(0, max - 1)}…` : text);
const clamp = (value: number, min: number, max: number) => Math.min(max, Math.max(min, value));

interface PlacedAgent { agent: DiagramAgent; slot: number; depth: number }
type Position = { x: number; top: number };

/** Dàn cây: mỗi lá một ô ngang, cha nằm giữa con đầu và con cuối; chặn vòng lặp parentId. */
function layoutTree(agents: DiagramAgent[]) {
  const ids = new Set(agents.map((agent) => agent.id));
  const children = new Map<string | null, DiagramAgent[]>();
  for (const agent of agents) {
    const key = agent.parentId && ids.has(agent.parentId) && agent.parentId !== agent.id ? agent.parentId : null;
    children.set(key, [...(children.get(key) ?? []), agent]);
  }
  const placed: PlacedAgent[] = [];
  let leaves = 0;
  let maxDepth = 0;
  const visit = (agent: DiagramAgent, depth: number, seen: Set<string>): number => {
    maxDepth = Math.max(maxDepth, depth);
    const kids = (children.get(agent.id) ?? []).filter((kid) => !seen.has(kid.id));
    let slot: number;
    if (kids.length) {
      const slots = kids.map((kid) => visit(kid, depth + 1, new Set(seen).add(kid.id)));
      slot = (slots[0] + slots[slots.length - 1]) / 2;
    } else {
      slot = leaves++;
    }
    placed.push({ agent, slot, depth });
    return slot;
  };
  for (const root of children.get(null) ?? []) visit(root, 0, new Set([root.id]));
  return { placed, leaves: Math.max(leaves, 1), maxDepth };
}

function loadPositions(): Record<string, Position> {
  try {
    const raw = window.localStorage.getItem(POSITIONS_KEY);
    return raw ? (JSON.parse(raw) as Record<string, Position>) : {};
  } catch { return {}; }
}

function savePositions(positions: Record<string, Position>) {
  try { window.localStorage.setItem(POSITIONS_KEY, JSON.stringify(positions)); } catch { /* chỉ là tiện ích theo trình duyệt */ }
}

/** Cạnh cha → con: đường cong bậc ba từ (x0, y0) tới (x3, y3), hai điểm điều khiển (x0, mid) và (x3, mid). */
type Curve = readonly [x0: number, y0: number, x3: number, y3: number, mid: number];

/** Keyframe của một hạt dữ liệu: chạy dọc cạnh với tốc độ đều (như `animateMotion`), hiện dần ở đầu, mờ dần ở cuối. */
function dataBitKeyframes([x0, y0, x3, y3, mid]: Curve): Keyframe[] {
  const SAMPLES = 64;
  const STEPS = 24;
  const at = (t: number) => {
    const u = 1 - t;
    return [x0 * (u * u * u + 3 * u * u * t) + x3 * (3 * u * t * t + t * t * t), y0 * u * u * u + mid * 3 * u * t + y3 * t * t * t];
  };
  const points = Array.from({ length: SAMPLES + 1 }, (_, i) => at(i / SAMPLES));
  const lengths = [0];
  for (let i = 1; i <= SAMPLES; i += 1) {
    lengths.push(lengths[i - 1] + Math.hypot(points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1]));
  }
  const total = lengths[SAMPLES] || 1;
  const frames: Keyframe[] = [];
  let j = 0;
  for (let k = 0; k <= STEPS; k += 1) {
    const offset = k / STEPS;
    const target = total * offset;
    while (j < SAMPLES - 1 && lengths[j + 1] < target) j += 1;
    const f = clamp((target - lengths[j]) / (lengths[j + 1] - lengths[j] || 1), 0, 1);
    const x = points[j][0] + (points[j + 1][0] - points[j][0]) * f;
    const y = points[j][1] + (points[j + 1][1] - points[j][1]) * f;
    const opacity = 0.75 * Math.min(1, offset / 0.15, (1 - offset) / 0.15);
    frames.push({ offset, opacity, transform: `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)` });
  }
  return frames;
}

/**
 * Hạt dữ liệu chạy trên các cạnh: Web Animations trên transform/opacity của phần tử HTML phủ lên sơ đồ, nên compositor
 * chạy và luồng chính rảnh. `animateMotion` của SVG trước đây vẽ lại cả sơ đồ mỗi khung hình (khoảng nửa luồng chính
 * của Trang chính khi CPU chậm 4×, Spec 140 D16). Giảm chuyển động thì không có hạt.
 */
function DataBits({ edges, width, height, scale }: {
  edges: { id: string; curve: Curve }[];
  width: number;
  height: number;
  scale: number;
}) {
  const reducedMotion = usePrefersReducedMotion();
  const bitRefs = useRef<Record<string, HTMLSpanElement | null>>({});
  const running = useRef(new Map<string, Animation>());
  const shape = edges.map((edge) => `${edge.id}:${edge.curve.join(',')}`).join('|');
  useEffect(() => {
    const previous = running.current;
    const next = new Map<string, Animation>();
    if (!reducedMotion) {
      edges.forEach((edge, index) => {
        const element = bitRefs.current[edge.id];
        if (!element || typeof element.animate !== 'function') return;
        const animation = element.animate(dataBitKeyframes(edge.curve), {
          duration: (7.5 + (index % 3)) * 1000, delay: ((index * 1.3) % 5) * 1000, iterations: Infinity, fill: 'backwards',
        });
        // Kéo agent làm đổi cạnh: hạt chạy tiếp từ chỗ cũ thay vì quay về đầu.
        const elapsed = previous.get(edge.id)?.currentTime;
        if (elapsed != null) animation.currentTime = elapsed;
        next.set(edge.id, animation);
      });
    }
    previous.forEach((animation) => animation.cancel());
    running.current = next;
    // `shape` gói id và hình của mọi cạnh; `edges` là mảng mới mỗi lần vẽ.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shape, reducedMotion]);
  useEffect(() => () => running.current.forEach((animation) => animation.cancel()), []);
  if (reducedMotion) return null;
  return (
    <div aria-hidden className="pointer-events-none absolute left-0 top-0 origin-top-left"
      style={{ width, height, transform: `scale(${scale})` }}>
      {edges.map((edge) => (
        <span key={edge.id} ref={(node) => { bitRefs.current[edge.id] = node; }}
          className="absolute -left-[4.5px] -top-[4.5px] h-[9px] w-[9px] opacity-0">
          <svg width="9" height="9" viewBox="-4.5 -4.5 9 9">
            <circle r="4.5" fill={colors.ambientParticle} fillOpacity="0.22" />
            <circle r="1.7" fill={colors.ambientParticle} fillOpacity="0.9" />
          </svg>
        </span>
      ))}
    </div>
  );
}

/**
 * Sơ đồ vẽ theo agent thật (registry): mascot mỗi agent một màu, trạng thái là chấm tròn cạnh tên.
 * Kéo (chuột/chạm) hoặc phím mũi tên để đổi vị trí; vị trí nhớ theo trình duyệt, không ghi lên server.
 */
function RegistryDiagram({ agents, selectedAgentId, onSelectAgent, className }: {
  agents: DiagramAgent[];
  selectedAgentId: string | null;
  onSelectAgent?: (id: string) => void;
  className: string;
}) {
  const { t } = useTranslation();
  const { placed, leaves, maxDepth } = layoutTree(agents);
  const [custom, setCustom] = useState<Record<string, Position>>(loadPositions);
  const svgRef = useRef<SVGSVGElement>(null);
  const frameRef = useRef<HTMLDivElement>(null);
  const [frameW, setFrameW] = useState(0);
  const contentRefs = useRef<Record<string, SVGGElement | null>>({});
  const [selectionBox, setSelectionBox] = useState<{ x: number; y: number; width: number; height: number } | null>(null);
  // Chạy sau mỗi lần render (vị trí/khung/tên có thể đổi); chỉ setState khi kích thước thật sự khác.
  useLayoutEffect(() => {
    const node = selectedAgentId ? contentRefs.current[selectedAgentId] : null;
    const box = node && typeof node.getBBox === 'function' ? node.getBBox() : null;
    const next = box
      ? { x: box.x - SELECTION_MARGIN, y: box.y - SELECTION_MARGIN, width: box.width + SELECTION_MARGIN * 2, height: box.height + SELECTION_MARGIN * 2 }
      : null;
    setSelectionBox((prev) => {
      if (!prev || !next) return next;
      const same = Math.abs(prev.x - next.x) < 0.5 && Math.abs(prev.y - next.y) < 0.5
        && Math.abs(prev.width - next.width) < 0.5 && Math.abs(prev.height - next.height) < 0.5;
      return same ? prev : next;
    });
  });
  useEffect(() => {
    const frame = frameRef.current;
    if (!frame || typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(([entry]) => setFrameW(Math.round(entry.contentRect.width)));
    observer.observe(frame);
    return () => observer.disconnect();
  }, []);
  const drag = useRef<{ id: string; startX: number; startY: number; origin: Position; moved: boolean } | null>(null);

  // Canvas co theo số lá để sơ đồ ít agent không bị thu nhỏ giữa khoảng trống lớn.
  const slotW = MAX_SLOT_W;
  const canvasW = Math.max(frameW || MIN_CANVAS_W, slotW * leaves + SIDE_PADDING * 2);
  const offset = (canvasW - slotW * leaves) / 2;
  const defaultPosition = ({ slot, depth }: PlacedAgent): Position => ({ x: offset + slotW * (slot + 0.5), top: TOP + depth * LEVEL_GAP });
  const halfWidth = (item: PlacedAgent) => (MASCOT_FRAME_W * scaleForDepth(item.depth)) / 2 + 10;
  // Vị trí đã kéo giữ px tuyệt đối; khung hẹp lại thì kẹp vào trong để không rơi khỏi sơ đồ.
  const positionOf = (item: PlacedAgent): Position => {
    const saved = custom[item.agent.id];
    if (!saved) return defaultPosition(item);
    return { x: clamp(saved.x, halfWidth(item), canvasW - halfWidth(item)), top: saved.top };
  };
  const mascotHeight = (depth: number) => MASCOT_FRAME_H * scaleForDepth(depth);
  const layoutHeight = TOP + maxDepth * LEVEL_GAP + mascotHeight(maxDepth) + BOTTOM_PADDING;
  const height = Math.max(layoutHeight, ...placed.map((item) => positionOf(item).top + mascotHeight(item.depth) + BOTTOM_PADDING));
  const byId = new Map(placed.map((item) => [item.agent.id, item]));
  const hasCustom = placed.some((item) => custom[item.agent.id]);

  const edges = placed.flatMap((item) => {
    const parent = item.agent.parentId ? byId.get(item.agent.parentId) : undefined;
    if (!parent) return [];
    const from = positionOf(parent);
    const to = positionOf(item);
    const y1 = from.top + mascotHeight(parent.depth) + 36;
    const y2 = to.top - 8;
    const mid = (y1 + y2) / 2;
    const curve: Curve = [from.x, y1, to.x, y2, mid];
    return [{ id: `${parent.agent.id}->${item.agent.id}`, d: `M ${from.x} ${y1} C ${from.x} ${mid}, ${to.x} ${mid}, ${to.x} ${y2}`, x1: from.x, y1, curve }];
  });
  const junctions = [...new Map(edges.map((edge) => [`${edge.x1}:${edge.y1}`, edge])).values()];

  const move = (item: PlacedAgent, next: Position) => {
    const half = halfWidth(item);
    return { x: clamp(next.x, half, canvasW - half), top: clamp(next.top, 4, MAX_TOP) };
  };
  const toSvgPoint = (event: React.PointerEvent) => {
    const svg = svgRef.current;
    const matrix = svg?.getScreenCTM();
    if (!svg || !matrix) return { x: event.clientX, y: event.clientY };
    const point = svg.createSVGPoint();
    point.x = event.clientX; point.y = event.clientY;
    const result = point.matrixTransform(matrix.inverse());
    return { x: result.x, y: result.y };
  };

  const onPointerDown = (event: React.PointerEvent<SVGGElement>, item: PlacedAgent) => {
    if (event.button !== 0) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    const point = toSvgPoint(event);
    drag.current = { id: item.agent.id, startX: point.x, startY: point.y, origin: positionOf(item), moved: false };
  };
  const onPointerMove = (event: React.PointerEvent<SVGGElement>, item: PlacedAgent) => {
    const current = drag.current;
    if (!current || current.id !== item.agent.id) return;
    const point = toSvgPoint(event);
    const dx = point.x - current.startX;
    const dy = point.y - current.startY;
    if (!current.moved && Math.hypot(dx, dy) < DRAG_THRESHOLD) return;
    current.moved = true;
    setCustom((prev) => ({ ...prev, [item.agent.id]: move(item, { x: current.origin.x + dx, top: current.origin.top + dy }) }));
  };
  const onPointerUp = (item: PlacedAgent) => {
    const current = drag.current;
    drag.current = null;
    if (!current || current.id !== item.agent.id) return;
    // Nhấn rồi thả tại chỗ là chọn agent; đã kéo thì chỉ lưu vị trí mới.
    if (!current.moved) onSelectAgent?.(item.agent.id);
    else setCustom((prev) => { savePositions(prev); return prev; });
  };
  const onKeyDown = (event: React.KeyboardEvent<SVGGElement>, item: PlacedAgent) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      onSelectAgent?.(item.agent.id);
      return;
    }
    const delta = { ArrowLeft: [-KEY_STEP, 0], ArrowRight: [KEY_STEP, 0], ArrowUp: [0, -KEY_STEP], ArrowDown: [0, KEY_STEP] }[event.key];
    if (!delta) return;
    event.preventDefault();
    const from = positionOf(item);
    setCustom((prev) => {
      const next = { ...prev, [item.agent.id]: move(item, { x: from.x + delta[0], top: from.top + delta[1] }) };
      savePositions(next);
      return next;
    });
  };
  const resetPositions = () => {
    setCustom({});
    try { window.localStorage.removeItem(POSITIONS_KEY); } catch { /* bỏ qua */ }
  };

  return (
    <div
      className={`relative w-full overflow-hidden rounded-2xl border border-[var(--border)] select-none flex flex-col items-center justify-center p-3 sm:p-5 bg-[var(--card)] ${className}`}
    >
      <div className="relative z-10 w-full flex flex-wrap items-center gap-2 pb-3 mb-2 border-b border-[var(--border)] px-1">
        <span className="flex flex-wrap items-center gap-3 text-xs text-[var(--muted-foreground)]">
          {(Object.keys(AGENT_STATUS_VIEW) as DiagramAgentStatus[]).map((status) => (
            <span key={status} className="flex items-center gap-1">
              <span className="h-2 w-2 rounded-full" style={{ background: AGENT_STATUS_VIEW[status].dot }} />
              {t(AGENT_STATUS_VIEW[status].labelKey)}
            </span>
          ))}
          {hasCustom && (
            <button type="button" onClick={resetPositions} className="font-medium link">
              {t('workspace.hierarchy.resetPositions')}
            </button>
          )}
        </span>
      </div>

      <div ref={frameRef} className="relative z-10 w-full flex-1 flex items-center justify-center">
        {agents.length === 0 ? (
          <p className="py-10 text-xs text-[var(--muted-foreground)]">{t('workspace.hierarchy.empty')}</p>
        ) : (
          <div className="relative w-full">
            <svg
              ref={svgRef}
              viewBox={`0 0 ${canvasW} ${height}`}
              className="w-full h-auto"
              style={{ overflow: 'visible' }}
              role="group"
              aria-label={`${t('workspace.hierarchy.title')}. ${t('workspace.hierarchy.dragHint')}`}
            >
              <DiagramDefs />
              <rect x="0" y="0" width={canvasW} height={height} fill="url(#circuitGridPattern)" />

              <g strokeLinecap="round" fill="none">
                {edges.map((edge) => (
                  <path key={edge.id} d={edge.d} stroke={colors.primaryCircuit} strokeWidth="2.4" />
                ))}
                {junctions.map((edge) => (
                  <circle key={`j-${edge.id}`} cx={edge.x1} cy={edge.y1} r="3.5" fill={colors.junctionCenter} />
                ))}
              </g>

              {placed.map((item) => {
                const { agent, depth } = item;
                const { x, top } = positionOf(item);
                const scale = scaleForDepth(depth);
                const bottom = top + mascotHeight(depth);
                const width = MASCOT_FRAME_W * scale;
                const status = AGENT_STATUS_VIEW[agent.status ?? 'idle'];
                const statusLabel = t(status.labelKey);
                const selected = selectedAgentId === agent.id;
                const dragging = drag.current?.id === agent.id && drag.current.moved;
                const label = truncate(agent.name, 22);
                return (
                  <g
                    key={agent.id}
                    className="agent-mascot-node"
                    style={{ cursor: dragging ? 'grabbing' : 'grab', touchAction: 'none' }}
                    role="button"
                    tabIndex={0}
                    aria-pressed={selected}
                    aria-label={`${agent.name} — ${agent.role} — ${statusLabel}`}
                    onPointerDown={(event) => onPointerDown(event, item)}
                    onPointerMove={(event) => onPointerMove(event, item)}
                    onPointerUp={() => onPointerUp(item)}
                    onPointerCancel={() => { drag.current = null; }}
                    onKeyDown={(event) => onKeyDown(event, item)}
                  >
                    <title>{`${agent.name}\n${agent.role}\n${statusLabel}\n${t('workspace.hierarchy.dragHint')}`}</title>
                    <ellipse cx={x} cy={bottom - 4} rx={width * 0.24} ry={scale} fill="url(#nodeShadowGradient)" />
                    {selected && selectionBox && (
                      <rect
                        x={selectionBox.x}
                        y={selectionBox.y}
                        width={selectionBox.width}
                        height={selectionBox.height}
                        rx="12"
                        fill={colors.selectionFill}
                        fillOpacity={colors.selectionOpacity}
                        stroke={colors.selectionStroke}
                        strokeWidth="1.8"
                        strokeDasharray="4 2"
                      />
                    )}
                    <g ref={(node) => { contentRefs.current[agent.id] = node; }}>
                    <CaiMascotSvgNode color={agent.color ?? 'blue'} anim={status.anim} scale={scale} cx={x} topY={top} />
                    <text x={x} y={bottom + 18} textAnchor="middle" fontSize={LABEL_FONT} fontWeight="600" fill="var(--foreground)" fontFamily="ui-sans-serif, system-ui, sans-serif">
                      <tspan fill={status.dot} fontSize="14" dy="1">●</tspan>
                      <tspan dx="4" dy="-1">{label}</tspan>
                    </text>
                    </g>
                  </g>
                );
              })}
            </svg>
            <DataBits edges={edges} width={canvasW} height={height} scale={frameW ? frameW / canvasW : 1} />
          </div>
        )}
      </div>
    </div>
  );
}
