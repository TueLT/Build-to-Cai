import React, { useState, useEffect } from 'react';
import { MascotSchemeName, GRID } from '../../lib/mascotSprites';
import { PixelMascotSvgNode, MascotActionFrame } from './PixelMascotSvgNode';

export interface MultiAgentArchitectureDiagramProps {
  onSelectAgent?: (id: string) => void;
  selectedAgentId?: string | null;
  theme?: 'light' | 'dark';
  className?: string;
}

export type { MascotActionFrame };

interface AgentNodeData {
  id: string;
  alias?: string;
  name: string;
  tier: 'Master' | 'Manager' | 'Worker';
  level: number;
  role: string;
  frame: MascotActionFrame;
  scheme: MascotSchemeName;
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
    frame: 'idle',
    scheme: 'phosphor',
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
    frame: 'laptop',
    scheme: 'blueprint',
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
    frame: 'idle',
    scheme: 'mint',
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
    frame: 'mailA',
    scheme: 'ember',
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
    frame: 'laptop',
    scheme: 'ice',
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
    frame: 'idle',
    scheme: 'ice',
    x: 340,
    y: 495,
  },
  {
    id: 'worker-2a',
    name: 'Worker 2-A',
    tier: 'Worker',
    level: 3,
    role: 'Inference Worker',
    frame: 'laptop',
    scheme: 'copper',
    x: 530,
    y: 495,
  },
  {
    id: 'worker-2b',
    name: 'Worker 2-B',
    tier: 'Worker',
    level: 3,
    role: 'Vector Indexer',
    frame: 'idle',
    scheme: 'copper',
    x: 670,
    y: 495,
  },
  {
    id: 'worker-3a',
    name: 'Worker 3-A',
    tier: 'Worker',
    level: 3,
    role: 'Payload Formatter',
    frame: 'mailA',
    scheme: 'bubblegum',
    x: 860,
    y: 495,
  },
  {
    id: 'worker-3b',
    name: 'Worker 3-B',
    tier: 'Worker',
    level: 3,
    role: 'Notification Assistant',
    frame: 'mailA',
    scheme: 'bubblegum',
    x: 1000,
    y: 495,
  },
];

// Tuyến truyền thư chạy chậm rãi (5s - 6.5s) và chỉ chạy 1 lần
const MAIL_PACKET_ROUTES = [
  // Tầng 1 (Master) -> Tầng 2 (Managers)
  {
    id: 'route-master-mgr1',
    path: 'M 600 140 V 215 H 270 V 272',
    dur: '6.5s',
    begin: '0.2s',
  },
  {
    id: 'route-master-mgr2',
    path: 'M 600 140 V 272',
    dur: '5.2s',
    begin: '1.2s',
  },
  {
    id: 'route-master-mgr3',
    path: 'M 600 140 V 215 H 930 V 272',
    dur: '6.5s',
    begin: '2.2s',
  },

  // Tầng 2 (Manager 1) -> 2 Worker 1-A & 1-B
  {
    id: 'route-mgr1-w1a',
    path: 'M 270 336 V 435 H 200 V 495',
    dur: '5.5s',
    begin: '2.8s',
  },
  {
    id: 'route-mgr1-w1b',
    path: 'M 270 336 V 435 H 340 V 495',
    dur: '5.5s',
    begin: '4.2s',
  },

  // Tầng 2 (Manager 2) -> 2 Worker 2-A & 2-B
  {
    id: 'route-mgr2-w2a',
    path: 'M 600 336 V 435 H 530 V 495',
    dur: '5.2s',
    begin: '2.2s',
  },
  {
    id: 'route-mgr2-w2b',
    path: 'M 600 336 V 435 H 670 V 495',
    dur: '5.2s',
    begin: '4.0s',
  },

  // Tầng 2 (Manager 3 - Đang phát thư) -> 2 Worker 3-A & 3-B
  {
    id: 'route-mgr3-w3a',
    path: 'M 930 336 V 435 H 860 V 495',
    dur: '5.5s',
    begin: '2.0s',
  },
  {
    id: 'route-mgr3-w3b',
    path: 'M 930 336 V 435 H 1000 V 495',
    dur: '5.5s',
    begin: '3.6s',
  },

  // Tuyến phản hồi báo cáo ngược (Worker -> Manager -> Master)
  {
    id: 'route-w2b-report',
    path: 'M 670 495 V 435 H 600 V 336',
    dur: '5.5s',
    begin: '5.2s',
  },
  {
    id: 'route-mgr3-report-master',
    path: 'M 930 272 V 215 H 600 V 140',
    dur: '6.5s',
    begin: '5.8s',
  },
];

// Hạt dữ liệu nền trôi lặp vô hạn trên các nhánh mạch, độc lập với chu kỳ "Phát lại thư"
// (giữ nền không "đứng im" ngoài lúc replay) — nhỏ, mờ, không cạnh tranh với mascot.
const AMBIENT_PARTICLE_ROUTES = [
  { id: 'amb-master-mgr1', path: 'M 600 140 V 215 H 270 V 272', dur: '9s', begin: '0s' },
  { id: 'amb-master-mgr2', path: 'M 600 140 V 272', dur: '7.5s', begin: '1.6s' },
  { id: 'amb-master-mgr3', path: 'M 600 140 V 215 H 930 V 272', dur: '9s', begin: '3.2s' },
  { id: 'amb-mgr1-w1a', path: 'M 270 336 V 435 H 200 V 495', dur: '8s', begin: '0.8s' },
  { id: 'amb-mgr2-w2b', path: 'M 600 336 V 435 H 670 V 495', dur: '8.5s', begin: '2.4s' },
  { id: 'amb-mgr3-w3b', path: 'M 930 336 V 435 H 1000 V 495', dur: '8s', begin: '4.4s' },
];

export const MultiAgentArchitectureDiagram: React.FC<MultiAgentArchitectureDiagramProps> = ({
  onSelectAgent,
  selectedAgentId,
  theme,
  className = '',
}) => {
  const [internalSelectedId, setInternalSelectedId] = useState<string>('master-1');
  const [transmissionKey, setTransmissionKey] = useState<number>(0);

  // Nhận diện Theme (Light / Dark) theo prop hoặc DOM data-theme
  const [isDark, setIsDark] = useState<boolean>(() => {
    if (theme) return theme === 'dark';
    if (typeof document !== 'undefined') {
      return (
        document.documentElement.getAttribute('data-theme') === 'dark' ||
        document.documentElement.classList.contains('dark')
      );
    }
    return false;
  });

  useEffect(() => {
    if (theme) {
      setIsDark(theme === 'dark');
      return;
    }
    const checkTheme = () => {
      const darkActive =
        document.documentElement.getAttribute('data-theme') === 'dark' ||
        document.documentElement.classList.contains('dark');
      setIsDark(darkActive);
    };
    checkTheme();
    const observer = new MutationObserver(checkTheme);
    observer.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['data-theme', 'class'],
    });
    return () => observer.disconnect();
  }, [theme]);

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

  const handleReplayTransmission = () => {
    setTransmissionKey((k) => k + 1);
  };

  // Bảng màu thích ứng theo Light / Dark mode
  const colors = {
    canvasBg: isDark ? '#090d16' : '#ffffff',
    primaryCircuit: isDark ? '#38bdf8' : '#2563eb', // Xanh cyan neon rực rỡ trong darkmode
    secondaryCircuit: isDark ? '#60a5fa' : '#3b82f6',
    junctionCenter: isDark ? '#0284c7' : '#1d4ed8',
    junctionDot: isDark ? '#38bdf8' : '#2563eb',
    junctionInner: isDark ? '#e0f2fe' : '#ffffff',
    junctionWorker: isDark ? '#60a5fa' : '#3b82f6',
    selectionStroke: isDark ? '#38bdf8' : '#2563eb',
    selectionFill: isDark ? '#38bdf8' : '#2563eb',
    selectionOpacity: isDark ? 0.12 : 0.06,
    envelopeBody: isDark ? '#0f172a' : '#ffffff',
    envelopeStroke: isDark ? '#38bdf8' : '#2563eb',
    envelopeGlow: isDark ? '#38bdf8' : '#2563eb',
    envelopeGlowOpacity: isDark ? 0.28 : 0.12,
    sealDot: isDark ? '#f87171' : '#ef4444',
    gridLine: isDark ? '#1e293b' : '#e2e8f0',
    gridDot: isDark ? '#334155' : '#cbd5e1',
    nodeShadow: isDark ? '#38bdf8' : '#2563eb',
    nodeShadowOpacity: isDark ? 0.32 : 0.16,
    roleLabel: isDark ? '#94a3b8' : '#64748b',
    ambientParticle: isDark ? '#7dd3fc' : '#60a5fa',
  };

  // Tọa độ Y chân mascot (dùng để neo bóng đổ + nhãn vai trò) theo chiều cao lưới sprite thật
  const getMascotBottomY = (topY: number, scale: number) => topY + GRID.h * scale;

  return (
    <div
      className={`relative w-full rounded-2xl border ${
        isDark
          ? 'border-zinc-800/90 bg-[#090d16] shadow-2xl'
          : 'border-slate-200/90 bg-white shadow-sm'
      } select-none flex flex-col items-center justify-center p-3 sm:p-5 ${className}`}
      style={{
        background: colors.canvasBg,
      }}
    >
      {/* Khung viền thanh điều khiển phía trên (Header Control Bar) */}
      <div
        className={`w-full flex items-center justify-between pb-3 mb-2 border-b ${
          isDark ? 'border-zinc-800/80' : 'border-slate-100'
        } px-1`}
      >
        <div className="flex items-center gap-2">
          <span
            className={`text-xs font-semibold tracking-wide ${
              isDark ? 'text-slate-200' : 'text-slate-700'
            }`}
          >
            Sơ đồ phân cấp Multi-Agent
          </span>
        </div>

        {/* Nút phát lại chu kỳ truyền thư 1 lần chậm */}
        <button
          type="button"
          onClick={handleReplayTransmission}
          title="Phát lại chu kỳ truyền thư 1 lần với vận tốc chậm"
          className={`flex items-center gap-1.5 px-3 py-1 rounded-lg text-xs font-medium transition-all ${
            isDark
              ? 'bg-cyan-950/50 hover:bg-cyan-900/60 text-cyan-300 border border-cyan-800/60'
              : 'bg-blue-50 hover:bg-blue-100 text-blue-700 border border-blue-200/70'
          }`}
        >
          <svg
            className="w-3.5 h-3.5"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <rect x="2" y="4" width="20" height="16" rx="2" />
            <path d="m22 7-8.97 5.7a1.94 1.94 0 0 1-2.06 0L2 7" />
          </svg>
          <span>Phát lại thư</span>
        </button>
      </div>

      {/* Main Diagram Canvas */}
      <div className="relative w-full flex-1 flex items-center justify-center max-w-[1200px]">
        <svg
          viewBox="0 0 1200 660"
          className="w-full h-auto max-h-[660px]"
          style={{ overflow: 'visible', background: colors.canvasBg }}
        >
          <defs>
            {/* Biểu tượng phong thư kỹ thuật số sắc nét theo Light / Dark Mode */}
            <g id="mailEnvelopePacket">
              {/* Vầng phát quang xung quanh phong thư */}
              <rect
                x="-12"
                y="-9"
                width="24"
                height="18"
                rx="3"
                fill={colors.envelopeGlow}
                fillOpacity={colors.envelopeGlowOpacity}
              />
              {/* Thân phong bì */}
              <rect
                x="-11"
                y="-8"
                width="22"
                height="16"
                rx="2"
                fill={colors.envelopeBody}
                stroke={colors.envelopeStroke}
                strokeWidth="1.8"
              />
              {/* Nắp gập phong thư hình chữ V */}
              <path
                d="M -11 -8 L 0 1.5 L 11 -8"
                fill="none"
                stroke={colors.envelopeStroke}
                strokeWidth="1.8"
                strokeLinejoin="round"
                strokeLinecap="round"
              />
              {/* Dấu niêm phong tròn */}
              <circle cx="0" cy="1.5" r="2.2" fill={colors.sealDot} />
            </g>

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
                strokeWidth="1"
                fill="none"
              />
              <circle cx="30" cy="30" r="1.4" fill={colors.gridDot} />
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
          <g className="circuits-static" strokeLinecap="round" strokeLinejoin="round">
            {/* Tầng 1 -> Tầng 2: chừa 20px phía dưới Master, 10px phía trên mỗi Manager */}
            <path d="M 600 160 V 215" stroke={colors.primaryCircuit} strokeWidth="2.8" fill="none" />
            <path d="M 270 215 H 930" stroke={colors.primaryCircuit} strokeWidth="2.5" fill="none" />
            <path d="M 270 215 V 262" stroke={colors.primaryCircuit} strokeWidth="2.5" fill="none" />
            <path d="M 600 215 V 262" stroke={colors.primaryCircuit} strokeWidth="2.5" fill="none" />
            <path d="M 930 215 V 262" stroke={colors.primaryCircuit} strokeWidth="2.5" fill="none" />

            {/* Các điểm tiếp hợp mạng lưới vi mạch */}
            <circle cx="600" cy="215" r="4.5" fill={colors.junctionCenter} />
            <circle cx="600" cy="215" r="2" fill={colors.junctionInner} />
            <circle cx="270" cy="215" r="4" fill={colors.junctionDot} />
            <circle cx="930" cy="215" r="4" fill={colors.junctionDot} />

            {/* Tầng 2 -> Tầng 3: Rẽ nhánh xuống 6 Worker */}
            {/* Dưới Manager 1: chừa 20px phía dưới Manager, 10px phía trên mỗi Worker */}
            <path
              d="M 270 356 V 435 M 200 435 H 340 M 200 435 V 485 M 340 435 V 485"
              stroke={colors.secondaryCircuit}
              strokeWidth="2.2"
              fill="none"
            />
            <circle cx="270" cy="435" r="3.5" fill={colors.junctionCenter} />
            <circle cx="200" cy="435" r="3" fill={colors.junctionWorker} />
            <circle cx="340" cy="435" r="3" fill={colors.junctionWorker} />

            {/* Dưới Manager 2: chừa 20px phía dưới Manager, 10px phía trên mỗi Worker */}
            <path
              d="M 600 356 V 435 M 530 435 H 670 M 530 435 V 485 M 670 435 V 485"
              stroke={colors.secondaryCircuit}
              strokeWidth="2.2"
              fill="none"
            />
            <circle cx="600" cy="435" r="3.5" fill={colors.junctionCenter} />
            <circle cx="530" cy="435" r="3" fill={colors.junctionWorker} />
            <circle cx="670" cy="435" r="3" fill={colors.junctionWorker} />

            {/* Dưới Manager 3: chừa 20px phía dưới Manager, 10px phía trên mỗi Worker */}
            <path
              d="M 930 356 V 435 M 860 435 H 1000 M 860 435 V 485 M 1000 435 V 485"
              stroke={colors.secondaryCircuit}
              strokeWidth="2.2"
              fill="none"
            />
            <circle cx="930" cy="435" r="3.5" fill={colors.junctionCenter} />
            <circle cx="860" cy="435" r="3" fill={colors.junctionWorker} />
            <circle cx="1000" cy="435" r="3" fill={colors.junctionWorker} />
          </g>

          {/* ========================================================= */}
          {/* TRUYỀN THƯ CHẠY 1 LẦN VỚI VẬN TỐC CHẬM RÃI (REPEAT = 1)   */}
          {/* ========================================================= */}
          <g key={transmissionKey} className="mail-transmissions" pointerEvents="none">
            {MAIL_PACKET_ROUTES.map((route) => (
              <g key={`${route.id}-${transmissionKey}`} opacity="0">
                <animate
                  attributeName="opacity"
                  values="0;1;1;1;0"
                  keyTimes="0;0.1;0.5;0.92;1"
                  dur={route.dur}
                  begin={route.begin}
                  repeatCount="1"
                  fill="freeze"
                />
                <g>
                  <animateMotion
                    dur={route.dur}
                    begin={route.begin}
                    repeatCount="1"
                    fill="freeze"
                    path={route.path}
                  />
                  <use href="#mailEnvelopePacket" />
                </g>
              </g>
            ))}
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
              cy={getMascotBottomY(70, 3.5) - 4}
              rx={32}
              ry={6}
              fill="url(#nodeShadowGradient)"
            />

            {/* Vòng viền đánh dấu mascot đang được chọn */}
            {isNodeSelected('master-1', 'nova') && (
              <rect
                x="546"
                y="55"
                width="108"
                height="98"
                rx="16"
                fill={colors.selectionFill}
                fillOpacity={colors.selectionOpacity}
                stroke={colors.selectionStroke}
                strokeWidth="1.8"
                strokeDasharray="4 2"
              />
            )}

            {/* Mascot: Master (Phosphor scheme, Standby/idle frame) */}
            <PixelMascotSvgNode
              frame="idle"
              scheme="phosphor"
              scale={3.5}
              cx={600}
              topY={70}
            />

            {/* Nhãn vai trò nhỏ dưới mascot */}
            <text
              x={600}
              y={getMascotBottomY(70, 3.5) + 12}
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
              cy={getMascotBottomY(272, 3.2) - 4}
              rx={28}
              ry={5.5}
              fill="url(#nodeShadowGradient)"
            />

            {isNodeSelected('manager-1', 'atlas') && (
              <rect
                x="220"
                y="259"
                width="100"
                height="90"
                rx="14"
                fill={colors.selectionFill}
                fillOpacity={colors.selectionOpacity}
                stroke={colors.selectionStroke}
                strokeWidth="1.8"
                strokeDasharray="4 2"
              />
            )}

            {/* Mascot: Manager 1 (Blueprint scheme, làm việc trên laptop) */}
            <PixelMascotSvgNode
              frame="laptop"
              scheme="blueprint"
              scale={3.2}
              cx={270}
              topY={272}
            />

            {/* Nhãn vai trò nhỏ dưới mascot */}
            <text
              x={270}
              y={getMascotBottomY(272, 3.2) + 11}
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
              cy={getMascotBottomY(272, 3.2) - 4}
              rx={28}
              ry={5.5}
              fill="url(#nodeShadowGradient)"
            />

            {isNodeSelected('manager-2', 'sage') && (
              <rect
                x="550"
                y="259"
                width="100"
                height="90"
                rx="14"
                fill={colors.selectionFill}
                fillOpacity={colors.selectionOpacity}
                stroke={colors.selectionStroke}
                strokeWidth="1.8"
                strokeDasharray="4 2"
              />
            )}

            {/* Mascot: Manager 2 (Mint scheme, Standby/idle frame) */}
            <PixelMascotSvgNode
              frame="idle"
              scheme="mint"
              scale={3.2}
              cx={600}
              topY={272}
            />

            {/* Nhãn vai trò nhỏ dưới mascot */}
            <text
              x={600}
              y={getMascotBottomY(272, 3.2) + 11}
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
              cy={getMascotBottomY(272, 3.2) - 4}
              rx={28}
              ry={5.5}
              fill="url(#nodeShadowGradient)"
            />

            {isNodeSelected('manager-3', 'quill') && (
              <rect
                x="880"
                y="259"
                width="100"
                height="90"
                rx="14"
                fill={colors.selectionFill}
                fillOpacity={colors.selectionOpacity}
                stroke={colors.selectionStroke}
                strokeWidth="1.8"
                strokeDasharray="4 2"
              />
            )}

            {/* Mascot: Manager 3 (Ember scheme, đang phát thư) */}
            <PixelMascotSvgNode
              frame="mailA"
              scheme="ember"
              scale={3.2}
              cx={930}
              topY={272}
            />

            {/* Nhãn vai trò nhỏ dưới mascot */}
            <text
              x={930}
              y={getMascotBottomY(272, 3.2) + 11}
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
                  cy={getMascotBottomY(worker.y, 2.9) - 4}
                  rx={22}
                  ry={4.5}
                  fill="url(#nodeShadowGradient)"
                />

                {selected && (
                  <rect
                    x={worker.x - 46}
                    y={worker.y - 13}
                    width={92}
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
                <PixelMascotSvgNode
                  frame={worker.frame}
                  scheme={worker.scheme}
                  scale={2.9}
                  cx={worker.x}
                  topY={worker.y}
                />

                {/* Nhãn vai trò nhỏ dưới mascot */}
                <text
                  x={worker.x}
                  y={getMascotBottomY(worker.y, 2.9) + 10}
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
