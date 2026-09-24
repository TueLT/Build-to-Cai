import React, { useState } from 'react';
import { CaiMascotAnim, CaiMascotColor, MASCOT_FRAME_H } from '../../lib/caiMascotSprite';
import { CaiMascotSvgNode } from './CaiMascotSvgNode';

export interface MultiAgentArchitectureDiagramProps {
  onSelectAgent?: (id: string) => void;
  selectedAgentId?: string | null;
  theme?: 'light' | 'dark';
  className?: string;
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
}) => {
  const [internalSelectedId, setInternalSelectedId] = useState<string>('master-1');

  const currentId = selectedAgentId || internalSelectedId;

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

  // Tọa độ Y chân mascot (dùng để neo bóng đổ + nhãn vai trò) theo chiều cao lưới sprite thật
  const getMascotBottomY = (topY: number, scale: number) => topY + MASCOT_FRAME_H * scale;

  return (
    <div
      className={`relative w-full overflow-hidden rounded-2xl border border-[var(--border)] shadow-2xl select-none flex flex-col items-center justify-center p-3 sm:p-5 bg-[var(--card)] ${className}`}
    >
      {/* Khung viền thanh điều khiển phía trên (Header Control Bar) */}
      <div className="relative z-10 w-full flex items-center pb-3 mb-2 border-b border-[var(--border)] px-1">
        <span className="text-xs font-semibold tracking-wide text-[var(--foreground)]">
          Sơ đồ phân cấp Multi-Agent
        </span>
      </div>

      {/* Main Diagram Canvas */}
      <div className="relative z-10 w-full flex-1 flex items-center justify-center max-w-[1200px]">
        <svg
          viewBox="0 0 1200 660"
          className="w-full h-auto max-h-[660px]"
          style={{ overflow: 'visible' }}
        >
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
