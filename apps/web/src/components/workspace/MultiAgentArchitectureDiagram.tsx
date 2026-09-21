import React, { useState, useEffect } from 'react';
import { MascotSchemeName } from '../../lib/mascotSprites';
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
    frame: 'idle',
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
    frame: 'laptop',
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
    frame: 'idle',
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
    frame: 'laptop',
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
    frame: 'laptop',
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
    frame: 'idle',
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
  };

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
          <span className="relative flex h-2 w-2">
            <span
              className={`animate-ping absolute inline-flex h-full w-full rounded-full ${
                isDark ? 'bg-cyan-400' : 'bg-blue-400'
              } opacity-75`}
            />
            <span
              className={`relative inline-flex rounded-full h-2 w-2 ${
                isDark ? 'bg-cyan-500' : 'bg-blue-600'
              }`}
            />
          </span>
          <span
            className={`text-xs font-semibold tracking-wide ${
              isDark ? 'text-slate-200' : 'text-slate-700'
            }`}
          >
            Sơ đồ phân cấp 1-3-6 Multi-Agent
          </span>
          <span
            className={`hidden sm:inline-block text-[11px] px-2 py-0.5 rounded-full font-mono ${
              isDark
                ? 'bg-zinc-800/80 text-zinc-400 border border-zinc-700/50'
                : 'bg-slate-100 text-slate-500 border border-slate-200/60'
            }`}
          >
            {isDark ? 'Dark Mode' : 'Light Mode'}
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
          </defs>

          {/* ========================================================= */}
          {/* MẠNG LƯỚI ĐƯỜNG NỐI PHÂN CẤP (LIGHT / DARK TƯƠNG PHẢN CAO) */}
          {/* ========================================================= */}
          <g className="circuits-static" strokeLinecap="round" strokeLinejoin="round">
            {/* Tầng 1 -> Tầng 2 */}
            <path d="M 600 140 V 215" stroke={colors.primaryCircuit} strokeWidth="2.8" fill="none" />
            <path d="M 270 215 H 930" stroke={colors.primaryCircuit} strokeWidth="2.5" fill="none" />
            <path d="M 270 215 V 272" stroke={colors.primaryCircuit} strokeWidth="2.5" fill="none" />
            <path d="M 600 215 V 272" stroke={colors.primaryCircuit} strokeWidth="2.5" fill="none" />
            <path d="M 930 215 V 272" stroke={colors.primaryCircuit} strokeWidth="2.5" fill="none" />

            {/* Các điểm tiếp hợp mạng lưới vi mạch */}
            <circle cx="600" cy="215" r="4.5" fill={colors.junctionCenter} />
            <circle cx="600" cy="215" r="2" fill={colors.junctionInner} />
            <circle cx="270" cy="215" r="4" fill={colors.junctionDot} />
            <circle cx="930" cy="215" r="4" fill={colors.junctionDot} />

            {/* Tầng 2 -> Tầng 3: Rẽ nhánh xuống 6 Worker */}
            {/* Dưới Manager 1 */}
            <path
              d="M 270 336 V 435 M 200 435 H 340 M 200 435 V 495 M 340 435 V 495"
              stroke={colors.secondaryCircuit}
              strokeWidth="2.2"
              fill="none"
            />
            <circle cx="270" cy="435" r="3.5" fill={colors.junctionCenter} />
            <circle cx="200" cy="435" r="3" fill={colors.junctionWorker} />
            <circle cx="340" cy="435" r="3" fill={colors.junctionWorker} />

            {/* Dưới Manager 2 */}
            <path
              d="M 600 336 V 435 M 530 435 H 670 M 530 435 V 495 M 670 435 V 495"
              stroke={colors.secondaryCircuit}
              strokeWidth="2.2"
              fill="none"
            />
            <circle cx="600" cy="435" r="3.5" fill={colors.junctionCenter} />
            <circle cx="530" cy="435" r="3" fill={colors.junctionWorker} />
            <circle cx="670" cy="435" r="3" fill={colors.junctionWorker} />

            {/* Dưới Manager 3 */}
            <path
              d="M 930 336 V 435 M 860 435 H 1000 M 860 435 V 495 M 1000 435 V 495"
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
            {/* Vòng viền đánh dấu mascot đang được chọn */}
            {isNodeSelected('master-1', 'nova') && (
              <rect
                x="555"
                y="63"
                width="90"
                height="82"
                rx="14"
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
              scale={2.9}
              cx={600}
              topY={70}
            />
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
            {isNodeSelected('manager-1', 'atlas') && (
              <rect
                x="228"
                y="266"
                width="84"
                height="76"
                rx="12"
                fill={colors.selectionFill}
                fillOpacity={colors.selectionOpacity}
                stroke={colors.selectionStroke}
                strokeWidth="1.8"
                strokeDasharray="4 2"
              />
            )}

            {/* Mascot: Manager 1 (Blueprint scheme, Standby/idle frame) */}
            <PixelMascotSvgNode
              frame="idle"
              scheme="blueprint"
              scale={2.7}
              cx={270}
              topY={272}
            />
          </g>

          {/* MANAGER 2 (GIỮA): ĐANG ON THE LAPTOP (TĨNH) */}
          <g
            id="agent-node-manager-2"
            className="cursor-pointer agent-mascot-node"
            role="button"
            tabIndex={0}
            aria-label={getAgentLabel('manager-2')}
            onClick={() => handleAgentClick('manager-2')}
            onKeyDown={(e) => handleAgentKeyDown(e, 'manager-2')}
          >
            {isNodeSelected('manager-2', 'sage') && (
              <rect
                x="558"
                y="266"
                width="84"
                height="76"
                rx="12"
                fill={colors.selectionFill}
                fillOpacity={colors.selectionOpacity}
                stroke={colors.selectionStroke}
                strokeWidth="1.8"
                strokeDasharray="4 2"
              />
            )}

            {/* Mascot: Manager 2 (Mint scheme, Laptop frame) */}
            <PixelMascotSvgNode
              frame="laptop"
              scheme="mint"
              scale={2.7}
              cx={600}
              topY={272}
            />
          </g>

          {/* MANAGER 3 (PHẢI): ĐANG GỬI THƯ (DELIVERING MAIL TĨNH) */}
          <g
            id="agent-node-manager-3"
            className="cursor-pointer agent-mascot-node"
            role="button"
            tabIndex={0}
            aria-label={getAgentLabel('manager-3')}
            onClick={() => handleAgentClick('manager-3')}
            onKeyDown={(e) => handleAgentKeyDown(e, 'manager-3')}
          >
            {isNodeSelected('manager-3', 'quill') && (
              <rect
                x="888"
                y="266"
                width="84"
                height="76"
                rx="12"
                fill={colors.selectionFill}
                fillOpacity={colors.selectionOpacity}
                stroke={colors.selectionStroke}
                strokeWidth="1.8"
                strokeDasharray="4 2"
              />
            )}

            {/* Mascot: Manager 3 (Ember scheme, Mail frame) */}
            <PixelMascotSvgNode
              frame="mailA"
              scheme="ember"
              scale={2.7}
              cx={930}
              topY={272}
            />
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
                {selected && (
                  <rect
                    x={worker.x - 38}
                    y={worker.y - 6}
                    width={76}
                    height={70}
                    rx="10"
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
                  scale={2.4}
                  cx={worker.x}
                  topY={worker.y}
                />
              </g>
            );
          })}
        </svg>
      </div>
    </div>
  );
};
