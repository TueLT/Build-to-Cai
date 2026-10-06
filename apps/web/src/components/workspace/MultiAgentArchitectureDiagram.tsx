import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { CaiMascotAnim, CaiMascotColor, MASCOT_FRAME_H, MASCOT_FRAME_W } from '../../lib/caiMascotSprite';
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
  theme?: 'light' | 'dark';
  className?: string;
  /** Có thì vẽ cây theo dữ liệu này (tự dàn layout); không có thì giữ sơ đồ mô phỏng 1-3-6 cũ. */
  agents?: DiagramAgent[];
}

interface AgentNodeData {
  id: string;
  alias?: string;
  name: string;
  tier: 'Master' | 'Manager' | 'Worker';
  level: number;
  role: string;
  /** Trạng thái công việc hiện tại — quyết định màu + animation của mascot:
      blue = không có công việc, yellow = đang chờ xử lý, red = đang xử lý.
      Chưa có nguồn trạng thái thật nên mặc định blue/idle cho toàn bộ agent. */
  anim: CaiMascotAnim;
  color: CaiMascotColor;
  x: number; // Center X coordinate
  y: number; // Top Y coordinate of the mascot
}

// Sơ đồ phân cấp 1-3-6 của hệ thống Multi-Agent
const AGENTS_DATA: AgentNodeData[] = [
  // Tầng 1: Master Agent (Top)
  {
    id: 'master-1',
    alias: 'nova',
    name: 'Master Agent',
    tier: 'Master',
    level: 1,
    role: 'Central Orchestration & Strategy',
    anim: 'idle',
    color: 'blue',
    x: 600,
    y: 70,
  },
  // Tầng 2: 3 Manager Agents (Middle)
  {
    id: 'manager-1',
    alias: 'atlas',
    name: 'Manager 1',
    tier: 'Manager',
    level: 2,
    role: 'Operations & Queue Guard',
    anim: 'idle',
    color: 'blue',
    x: 270,
    y: 272,
  },
  {
    id: 'manager-2',
    alias: 'sage',
    name: 'Manager 2',
    tier: 'Manager',
    level: 2,
    role: 'Data Analysis & Synthesis',
    anim: 'idle',
    color: 'blue',
    x: 600,
    y: 272,
  },
  {
    id: 'manager-3',
    alias: 'quill',
    name: 'Manager 3',
    tier: 'Manager',
    level: 2,
    role: 'Event Dispatch & Gateway',
    anim: 'idle',
    color: 'blue',
    x: 930,
    y: 272,
  },
  // Tầng 3: 6 Worker Agents (Bottom - 3 Cặp thẳng hàng dưới 3 Manager)
  {
    id: 'worker-1a',
    alias: 'scout',
    name: 'Worker 1-A',
    tier: 'Worker',
    level: 3,
    role: 'ETL Pipeline Worker',
    anim: 'idle',
    color: 'blue',
    x: 200,
    y: 495,
  },
  {
    id: 'worker-1b',
    alias: 'echo',
    name: 'Worker 1-B',
    tier: 'Worker',
    level: 3,
    role: 'Quality Validator',
    anim: 'idle',
    color: 'blue',
    x: 340,
    y: 495,
  },
  {
    id: 'worker-2a',
    name: 'Worker 2-A',
    tier: 'Worker',
    level: 3,
    role: 'Inference Worker',
    anim: 'idle',
    color: 'blue',
    x: 530,
    y: 495,
  },
  {
    id: 'worker-2b',
    name: 'Worker 2-B',
    tier: 'Worker',
    level: 3,
    role: 'Vector Indexer',
    anim: 'idle',
    color: 'blue',
    x: 670,
    y: 495,
  },
  {
    id: 'worker-3a',
    name: 'Worker 3-A',
    tier: 'Worker',
    level: 3,
    role: 'Payload Formatter',
    anim: 'idle',
    color: 'blue',
    x: 860,
    y: 495,
  },
  {
    id: 'worker-3b',
    name: 'Worker 3-B',
    tier: 'Worker',
    level: 3,
    role: 'Notification Assistant',
    anim: 'idle',
    color: 'blue',
    x: 1000,
    y: 495,
  },
];

// Dùng biến CSS theme của app (xem [data-theme="dark"] trong styles.css) thay vì mã màu cố định,
// để canvas tự đổi sáng/tối theo light/dark mode — cùng cách HierarchyTree.tsx đang làm với
// var(--connector) cho đường nối.
const colors = {
  primaryCircuit: 'var(--connector)',
  secondaryCircuit: 'var(--connector)',
  junctionCenter: 'var(--blue)',
  selectionStroke: 'var(--blue)',
  selectionFill: 'var(--blue)',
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
      {/* Hạt dữ liệu nền nhỏ, có quầng sáng mờ, dùng cho tuyến trôi lặp vô hạn */}
      <g id="ambientDataBit">
        <circle r="4.5" fill={colors.ambientParticle} fillOpacity="0.22" />
        <circle r="1.7" fill={colors.ambientParticle} fillOpacity="0.9" />
      </g>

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

// Đường nối phân cấp dạng cong mềm (bezier dọc) — dùng chung cho mạch tĩnh và hạt trôi nền,
// thay cho lối đi vuông góc (V/H) cũ để tuyến nhìn mượt hơn.
const EDGE_MASTER_MGR1 = 'M 600 160 C 600 211, 270 211, 270 262';
const EDGE_MASTER_MGR2 = 'M 600 160 V 262';
const EDGE_MASTER_MGR3 = 'M 600 160 C 600 211, 930 211, 930 262';

const EDGE_MGR1_W1A = 'M 270 336 C 270 410, 200 410, 200 485';
const EDGE_MGR1_W1B = 'M 270 336 C 270 410, 340 410, 340 485';
const EDGE_MGR2_W2A = 'M 600 336 C 600 410, 530 410, 530 485';
const EDGE_MGR2_W2B = 'M 600 336 C 600 410, 670 410, 670 485';
const EDGE_MGR3_W3A = 'M 930 336 C 930 410, 860 410, 860 485';
const EDGE_MGR3_W3B = 'M 930 336 C 930 410, 1000 410, 1000 485';

// Hạt dữ liệu nền trôi lặp vô hạn trên các nhánh mạch — nhỏ, mờ, không cạnh tranh với mascot.
const AMBIENT_PARTICLE_ROUTES = [
  { id: 'amb-master-mgr1', path: EDGE_MASTER_MGR1, dur: '9s', begin: '0s' },
  { id: 'amb-master-mgr2', path: EDGE_MASTER_MGR2, dur: '7.5s', begin: '1.6s' },
  { id: 'amb-master-mgr3', path: EDGE_MASTER_MGR3, dur: '9s', begin: '3.2s' },
  { id: 'amb-mgr1-w1a', path: EDGE_MGR1_W1A, dur: '8s', begin: '0.8s' },
  { id: 'amb-mgr2-w2b', path: EDGE_MGR2_W2B, dur: '8.5s', begin: '2.4s' },
  { id: 'amb-mgr3-w3b', path: EDGE_MGR3_W3B, dur: '8s', begin: '4.4s' },
];

export const MultiAgentArchitectureDiagram: React.FC<MultiAgentArchitectureDiagramProps> = ({
  onSelectAgent,
  selectedAgentId,
  theme,
  className = '',
  agents,
}) => {
  const { t } = useTranslation();
  const [internalSelectedId, setInternalSelectedId] = useState<string>('master-1');

  const currentId = selectedAgentId || internalSelectedId;

  if (agents) {
    return <RegistryDiagram agents={agents} selectedAgentId={selectedAgentId ?? null} onSelectAgent={onSelectAgent} className={className} />;
  }

  const isNodeSelected = (id: string, alias?: string) => {
    return currentId === id || (alias && currentId === alias);
  };

  const handleAgentClick = (id: string) => {
    setInternalSelectedId(id);
    if (onSelectAgent) {
      onSelectAgent(id);
    }
  };

  const handleAgentKeyDown = (event: React.KeyboardEvent<SVGGElement>, id: string) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      handleAgentClick(id);
    }
  };

  const getAgentLabel = (id: string) => {
    const agent = AGENTS_DATA.find((a) => a.id === id);
    return agent ? `${agent.name} — ${agent.role}` : id;
  };


  // Tọa độ Y chân mascot (dùng để neo bóng đổ + nhãn vai trò) theo chiều cao lưới sprite thật
  const getMascotBottomY = (topY: number, scale: number) => topY + MASCOT_FRAME_H * scale;

  return (
    <div
      className={`relative w-full overflow-hidden rounded-2xl border border-[var(--border)] shadow-2xl select-none flex flex-col items-center justify-center p-3 sm:p-5 bg-[var(--card)] ${className}`}
    >
      {/* Khung viền thanh điều khiển phía trên (Header Control Bar) */}
      <div className="relative z-10 w-full flex items-center pb-3 mb-2 border-b border-[var(--border)] px-1">
        <span className="text-xs font-semibold tracking-wide text-[var(--foreground)]">
          {t('hierarchy.diagramTitle')}
        </span>
      </div>

      {/* Main Diagram Canvas */}
      <div className="relative z-10 w-full flex-1 flex items-center justify-center max-w-[1200px]">
        <svg
          viewBox="0 0 1200 660"
          className="w-full h-auto max-h-[660px]"
          style={{ overflow: 'visible' }}
        >
          <DiagramDefs />

          {/* Nền lưới mạch mờ phủ toàn canvas */}
          <rect x="0" y="0" width="1200" height="660" fill="url(#circuitGridPattern)" />

          {/* ========================================================= */}
          {/* MẠNG LƯỚI ĐƯỜNG NỐI PHÂN CẤP (LIGHT / DARK TƯƠNG PHẢN CAO) */}
          {/* ========================================================= */}
          <g className="circuits-static" strokeLinecap="round" strokeLinejoin="round" fill="none">
            {/* Tầng 1 -> Tầng 2: đường cong mềm toả từ chân Master xuống 3 Manager */}
            <path d={EDGE_MASTER_MGR1} stroke={colors.primaryCircuit} strokeWidth="2.6" />
            <path d={EDGE_MASTER_MGR2} stroke={colors.primaryCircuit} strokeWidth="2.6" />
            <path d={EDGE_MASTER_MGR3} stroke={colors.primaryCircuit} strokeWidth="2.6" />
            <circle cx="600" cy="160" r="4" fill={colors.junctionCenter} />

            {/* Tầng 2 -> Tầng 3: đường cong mềm toả từ chân mỗi Manager xuống 2 Worker */}
            <path d={EDGE_MGR1_W1A} stroke={colors.secondaryCircuit} strokeWidth="2.2" />
            <path d={EDGE_MGR1_W1B} stroke={colors.secondaryCircuit} strokeWidth="2.2" />
            <circle cx="270" cy="336" r="3.5" fill={colors.junctionCenter} />

            <path d={EDGE_MGR2_W2A} stroke={colors.secondaryCircuit} strokeWidth="2.2" />
            <path d={EDGE_MGR2_W2B} stroke={colors.secondaryCircuit} strokeWidth="2.2" />
            <circle cx="600" cy="336" r="3.5" fill={colors.junctionCenter} />

            <path d={EDGE_MGR3_W3A} stroke={colors.secondaryCircuit} strokeWidth="2.2" />
            <path d={EDGE_MGR3_W3B} stroke={colors.secondaryCircuit} strokeWidth="2.2" />
            <circle cx="930" cy="336" r="3.5" fill={colors.junctionCenter} />
          </g>

          {/* ========================================================= */}
          {/* HẠT DỮ LIỆU NỀN TRÔI LẶP VÔ HẠN (KHÔNG PHỤ THUỘC REPLAY)  */}
          {/* ========================================================= */}
          <g className="ambient-particles" pointerEvents="none">
            {AMBIENT_PARTICLE_ROUTES.map((route) => (
              <g key={route.id} opacity="0.75">
                <animate
                  attributeName="opacity"
                  values="0;0.75;0.75;0"
                  keyTimes="0;0.15;0.85;1"
                  dur={route.dur}
                  begin={route.begin}
                  repeatCount="indefinite"
                />
                <g>
                  <animateMotion
                    dur={route.dur}
                    begin={route.begin}
                    repeatCount="indefinite"
                    path={route.path}
                  />
                  <use href="#ambientDataBit" />
                </g>
              </g>
            ))}
          </g>

          {/* ========================================================= */}
          {/* TẦNG 1: MASTER AGENT MASCOT (STANDBY TĨNH)                */}
          {/* ========================================================= */}
          <g
            id="agent-node-master-1"
            className="cursor-pointer agent-mascot-node"
            role="button"
            tabIndex={0}
            aria-label={getAgentLabel('master-1')}
            onClick={() => handleAgentClick('master-1')}
            onKeyDown={(e) => handleAgentKeyDown(e, 'master-1')}
          >
            {/* Bóng đổ dưới chân mascot */}
            <ellipse
              cx={600}
              cy={getMascotBottomY(70, 6) - 4}
              rx={32}
              ry={6}
              fill="url(#nodeShadowGradient)"
            />

            {/* Vòng viền đánh dấu mascot đang được chọn */}
            {isNodeSelected('master-1', 'nova') && (
              <rect
                x="531"
                y="55"
                width="137"
                height="98"
                rx="16"
                fill={colors.selectionFill}
                fillOpacity={colors.selectionOpacity}
                stroke={colors.selectionStroke}
                strokeWidth="1.8"
                strokeDasharray="4 2"
              />
            )}

            {/* Mascot: Master (Xanh lam — không có công việc) */}
            <CaiMascotSvgNode
              color="blue"
              anim="idle"
              scale={6}
              cx={600}
              topY={70}
            />

            {/* Nhãn vai trò nhỏ dưới mascot */}
            <text
              x={600}
              y={getMascotBottomY(70, 6) + 12}
              textAnchor="middle"
              fontSize="10"
              fontWeight="600"
              fill={colors.roleLabel}
              fontFamily="ui-sans-serif, system-ui, sans-serif"
            >
              Central Orchestration & Strategy
            </text>
          </g>

          {/* ========================================================= */}
          {/* TẦNG 2: 3 MANAGER AGENTS (TĨNH THEO 3 TƯ THẾ)             */}
          {/* ========================================================= */}

          {/* MANAGER 1 (TRÁI): ĐANG KHÔNG LÀM GÌ (STANDBY TĨNH) */}
          <g
            id="agent-node-manager-1"
            className="cursor-pointer agent-mascot-node"
            role="button"
            tabIndex={0}
            aria-label={getAgentLabel('manager-1')}
            onClick={() => handleAgentClick('manager-1')}
            onKeyDown={(e) => handleAgentKeyDown(e, 'manager-1')}
          >
            {/* Bóng đổ dưới chân mascot */}
            <ellipse
              cx={270}
              cy={getMascotBottomY(272, 5.5) - 4}
              rx={28}
              ry={5.5}
              fill="url(#nodeShadowGradient)"
            />

            {isNodeSelected('manager-1', 'atlas') && (
              <rect
                x="207"
                y="259"
                width="127"
                height="90"
                rx="14"
                fill={colors.selectionFill}
                fillOpacity={colors.selectionOpacity}
                stroke={colors.selectionStroke}
                strokeWidth="1.8"
                strokeDasharray="4 2"
              />
            )}

            {/* Mascot: Manager 1 (Xanh lam — không có công việc) */}
            <CaiMascotSvgNode
              color="blue"
              anim="idle"
              scale={5.5}
              cx={270}
              topY={272}
            />

            {/* Nhãn vai trò nhỏ dưới mascot */}
            <text
              x={270}
              y={getMascotBottomY(272, 5.5) + 11}
              textAnchor="middle"
              fontSize="9"
              fontWeight="600"
              fill={colors.roleLabel}
              fontFamily="ui-sans-serif, system-ui, sans-serif"
            >
              Operations & Queue Guard
            </text>
          </g>

          {/* MANAGER 2 (GIỮA) */}
          <g
            id="agent-node-manager-2"
            className="cursor-pointer agent-mascot-node"
            role="button"
            tabIndex={0}
            aria-label={getAgentLabel('manager-2')}
            onClick={() => handleAgentClick('manager-2')}
            onKeyDown={(e) => handleAgentKeyDown(e, 'manager-2')}
          >
            {/* Bóng đổ dưới chân mascot */}
            <ellipse
              cx={600}
              cy={getMascotBottomY(272, 5.5) - 4}
              rx={28}
              ry={5.5}
              fill="url(#nodeShadowGradient)"
            />

            {isNodeSelected('manager-2', 'sage') && (
              <rect
                x="537"
                y="259"
                width="127"
                height="90"
                rx="14"
                fill={colors.selectionFill}
                fillOpacity={colors.selectionOpacity}
                stroke={colors.selectionStroke}
                strokeWidth="1.8"
                strokeDasharray="4 2"
              />
            )}

            {/* Mascot: Manager 2 (Xanh lam — không có công việc) */}
            <CaiMascotSvgNode
              color="blue"
              anim="idle"
              scale={5.5}
              cx={600}
              topY={272}
            />

            {/* Nhãn vai trò nhỏ dưới mascot */}
            <text
              x={600}
              y={getMascotBottomY(272, 5.5) + 11}
              textAnchor="middle"
              fontSize="9"
              fontWeight="600"
              fill={colors.roleLabel}
              fontFamily="ui-sans-serif, system-ui, sans-serif"
            >
              Data Analysis & Synthesis
            </text>
          </g>

          {/* MANAGER 3 (PHẢI) */}
          <g
            id="agent-node-manager-3"
            className="cursor-pointer agent-mascot-node"
            role="button"
            tabIndex={0}
            aria-label={getAgentLabel('manager-3')}
            onClick={() => handleAgentClick('manager-3')}
            onKeyDown={(e) => handleAgentKeyDown(e, 'manager-3')}
          >
            {/* Bóng đổ dưới chân mascot */}
            <ellipse
              cx={930}
              cy={getMascotBottomY(272, 5.5) - 4}
              rx={28}
              ry={5.5}
              fill="url(#nodeShadowGradient)"
            />

            {isNodeSelected('manager-3', 'quill') && (
              <rect
                x="867"
                y="259"
                width="127"
                height="90"
                rx="14"
                fill={colors.selectionFill}
                fillOpacity={colors.selectionOpacity}
                stroke={colors.selectionStroke}
                strokeWidth="1.8"
                strokeDasharray="4 2"
              />
            )}

            {/* Mascot: Manager 3 (Xanh lam — không có công việc) */}
            <CaiMascotSvgNode
              color="blue"
              anim="idle"
              scale={5.5}
              cx={930}
              topY={272}
            />

            {/* Nhãn vai trò nhỏ dưới mascot */}
            <text
              x={930}
              y={getMascotBottomY(272, 5.5) + 11}
              textAnchor="middle"
              fontSize="9"
              fontWeight="600"
              fill={colors.roleLabel}
              fontFamily="ui-sans-serif, system-ui, sans-serif"
            >
              Event Dispatch & Gateway
            </text>
          </g>

          {/* ========================================================= */}
          {/* TẦNG 3: 6 WORKER AGENTS (TĨNH THEO CẶP DƯỚI MANAGERS)     */}
          {/* ========================================================= */}
          {AGENTS_DATA.filter((a) => a.tier === 'Worker').map((worker) => {
            const selected = isNodeSelected(worker.id, worker.alias);

            return (
              <g
                key={worker.id}
                id={`agent-node-${worker.id}`}
                className="cursor-pointer agent-mascot-node"
                role="button"
                tabIndex={0}
                aria-label={getAgentLabel(worker.id)}
                onClick={() => handleAgentClick(worker.id)}
                onKeyDown={(e) => handleAgentKeyDown(e, worker.id)}
              >
                {/* Bóng đổ dưới chân mascot */}
                <ellipse
                  cx={worker.x}
                  cy={getMascotBottomY(worker.y, 5) - 4}
                  rx={22}
                  ry={4.5}
                  fill="url(#nodeShadowGradient)"
                />

                {selected && (
                  <rect
                    x={worker.x - 58}
                    y={worker.y - 13}
                    width={117}
                    height={84}
                    rx="12"
                    fill={colors.selectionFill}
                    fillOpacity={colors.selectionOpacity}
                    stroke={colors.selectionStroke}
                    strokeWidth="1.8"
                    strokeDasharray="4 2"
                  />
                )}

                {/* Mascot của người dùng cho từng Worker */}
                <CaiMascotSvgNode
                  color={worker.color}
                  anim={worker.anim}
                  scale={5}
                  cx={worker.x}
                  topY={worker.y}
                />

                {/* Nhãn vai trò nhỏ dưới mascot */}
                <text
                  x={worker.x}
                  y={getMascotBottomY(worker.y, 5) + 10}
                  textAnchor="middle"
                  fontSize="8"
                  fontWeight="600"
                  fill={colors.roleLabel}
                  fontFamily="ui-sans-serif, system-ui, sans-serif"
                >
                  {worker.role}
                </text>
              </g>
            );
          })}
        </svg>
      </div>
    </div>
  );
};

/** Trạng thái hiển thị bằng chấm tròn cạnh tên; mascot giữ màu riêng của từng agent. */
export const AGENT_STATUS_VIEW: Record<DiagramAgentStatus, { anim: CaiMascotAnim; labelKey: string; dot: string }> = {
  idle: { anim: 'idle', labelKey: 'workspace.hierarchy.status.idle', dot: 'var(--muted-foreground)' },
  waiting: { anim: 'wave', labelKey: 'workspace.hierarchy.status.waiting', dot: 'var(--amber)' },
  working: { anim: 'walk', labelKey: 'workspace.hierarchy.status.working', dot: 'var(--green)' },
};

/** Màu mascot theo `agent_id` (băm ổn định): một agent giữ một màu ở mọi nơi, kể cả khi danh bạ thêm/bớt agent.
    Năm màu nên hai agent có thể trùng màu; tên luôn đi kèm nên màu chỉ để nhận diện nhanh. */
const AGENT_PALETTE: CaiMascotColor[] = ['blue', 'purple', 'green', 'yellow', 'red'];
export function agentMascotColor(agentId: string): CaiMascotColor {
  let hash = 0;
  for (let i = 0; i < agentId.length; i += 1) hash = (hash * 31 + agentId.charCodeAt(i)) >>> 0;
  return AGENT_PALETTE[hash % AGENT_PALETTE.length];
}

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
    return [{ id: `${parent.agent.id}->${item.agent.id}`, d: `M ${from.x} ${y1} C ${from.x} ${mid}, ${to.x} ${mid}, ${to.x} ${y2}`, x1: from.x, y1 }];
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
            <button type="button" onClick={resetPositions} className="font-medium text-[var(--blue)] hover:underline">
              {t('workspace.hierarchy.resetPositions')}
            </button>
          )}
        </span>
      </div>

      <div ref={frameRef} className="relative z-10 w-full flex-1 flex items-center justify-center">
        {agents.length === 0 ? (
          <p className="py-10 text-xs text-[var(--muted-foreground)]">{t('workspace.hierarchy.empty')}</p>
        ) : (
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

            <g pointerEvents="none">
              {edges.map((edge, index) => {
                const dur = `${7.5 + (index % 3)}s`;
                const begin = `${(index * 1.3) % 5}s`;
                return (
                  <g key={`p-${edge.id}`} opacity="0.75">
                    <animate attributeName="opacity" values="0;0.75;0.75;0" keyTimes="0;0.15;0.85;1" dur={dur} begin={begin} repeatCount="indefinite" />
                    <g>
                      <animateMotion dur={dur} begin={begin} repeatCount="indefinite" path={edge.d} />
                      <use href="#ambientDataBit" />
                    </g>
                  </g>
                );
              })}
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
        )}
      </div>
    </div>
  );
}
