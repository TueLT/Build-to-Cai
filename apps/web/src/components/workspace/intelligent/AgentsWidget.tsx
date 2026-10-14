import React, { useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import type { TaskView } from '../../../api/client';
import { useAgentActivity } from '../../../api/useAgentActivity';
import { useAgentHierarchy } from '../../../api/useAgentHierarchy';
import { MASCOT_FRAME_H, MASCOT_FRAME_W, type CaiMascotColor } from '../../../lib/caiMascotSprite';
import { ApiErrorBanner } from '../../common/ApiStateBanner';
import { LoadingRegion } from '../../common/Loading';
import { CaiMascotSvgNode } from '../CaiMascotSvgNode';
import { AGENT_STATUS_VIEW, agentMascotColor, type DiagramAgentStatus } from '../MultiAgentArchitectureDiagram';
import { agentStatus } from '../RegistryAgentProfile';
import { HierarchySection } from '../WorkspaceView';
import type { WidgetSize } from './widgetSpec';

/**
 * Widget "Sơ đồ agent" đổi cách trình bày theo cỡ, thay vì thu nhỏ cả sơ đồ:
 * - L: sơ đồ phân cấp đầy đủ (kéo, chọn agent như trước);
 * - M: cây đội ngũ — mỗi agent một dòng (mascot, tên, mô tả, trạng thái), agent được giao việc thụt vào dưới agent giao;
 * - S: "điểm danh" — lưới mascot kèm mã ngắn và chấm trạng thái, trên cùng là đếm agent theo trạng thái.
 * Bấm một agent ở mọi cỡ đều mở hồ sơ ở panel phải.
 */

interface AgentRow {
  id: string;
  name: string;
  description: string;
  status: DiagramAgentStatus;
  color: CaiMascotColor;
  children: AgentRow[];
}

const STATUS_ORDER: DiagramAgentStatus[] = ['working', 'waiting', 'idle'];

/** "A01 Quản lý đội xe" → mã "A01" + tên "Quản lý đội xe"; tên không có mã thì lấy 3 ký tự đầu làm mã. */
function splitName(name: string): { code: string; label: string } {
  const match = /^([A-Za-z]{1,3}\d{1,3})\s+(.+)$/.exec(name.trim());
  if (match) return { code: match[1], label: match[2] };
  return { code: name.trim().slice(0, 3), label: name };
}

export function Mascot({ color, status, pixel }: { color: CaiMascotColor; status: DiagramAgentStatus; pixel: number }) {
  const width = MASCOT_FRAME_W * pixel;
  const height = MASCOT_FRAME_H * pixel;
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} shapeRendering="crispEdges" aria-hidden className="block flex-none">
      <CaiMascotSvgNode color={color} anim={AGENT_STATUS_VIEW[status].anim} scale={pixel} cx={width / 2} topY={0} />
    </svg>
  );
}

function StatusDot({ status }: { status: DiagramAgentStatus }) {
  return <span className="inline-block h-2 w-2 flex-none rounded-full" style={{ background: AGENT_STATUS_VIEW[status].dot }} />;
}

export function AgentsWidget({ size, devUser, tasks, selectedAgentId, onSelectAgent }: {
  size: WidgetSize;
  devUser: string;
  tasks: TaskView[];
  selectedAgentId: string | null;
  onSelectAgent: (id: string) => void;
}) {
  const { t } = useTranslation();
  const { agents, parentOf, error, loading, reload } = useAgentHierarchy(devUser);
  const activity = useAgentActivity(devUser);

  const { roots, flat } = useMemo(() => {
    const rows = new Map<string, AgentRow>(agents.map((agent) => [agent.agent_id, {
      id: agent.agent_id,
      name: agent.name,
      description: agent.description ?? '',
      status: agentStatus(agent.agent_id, activity, tasks),
      color: agentMascotColor(agent.agent_id),
      children: [],
    }]));
    const top: AgentRow[] = [];
    rows.forEach((row) => {
      const parent = parentOf[row.id];
      const parentRow = parent ? rows.get(parent) : undefined;
      if (parentRow) parentRow.children.push(row); else top.push(row);
    });
    // Agent có đội (giao việc cho agent khác) lên trước.
    top.sort((a, b) => b.children.length - a.children.length);
    return { roots: top, flat: [...rows.values()] };
  }, [agents, parentOf, activity, tasks]);

  if (size === 'l') {
    return <HierarchySection devUser={devUser} tasks={tasks} selectedAgentId={selectedAgentId} onSelectAgent={onSelectAgent} bare />;
  }
  if (loading && !agents.length) return <LoadingRegion loading label={t('workspace.hierarchy.loading')} />;
  if (error) return <ApiErrorBanner error={error} onRetry={reload} />;

  if (size === 's') {
    const counts = STATUS_ORDER.map((status) => [status, flat.filter((row) => row.status === status).length] as const);
    return (
      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-[var(--muted-foreground)]">
          <span className="font-semibold text-[var(--foreground)]">{t('intelligentWs.agents.count', { count: flat.length })}</span>
          {counts.filter(([, count]) => count > 0).map(([status, count]) => (
            <span key={status} className="flex items-center gap-1"><StatusDot status={status} />{count} {t(AGENT_STATUS_VIEW[status].labelKey)}</span>
          ))}
        </div>
        <ul className="grid grid-cols-[repeat(auto-fill,minmax(64px,1fr))] gap-1">
          {flat.map((row) => {
            const { code, label } = splitName(row.name);
            return (
              <li key={row.id}>
                <button type="button" onClick={() => onSelectAgent(row.id)} title={`${row.name} · ${t(AGENT_STATUS_VIEW[row.status].labelKey)}`}
                  aria-pressed={selectedAgentId === row.id} aria-label={label}
                  className={`flex w-full flex-col items-center gap-1 rounded-lg px-1 py-2 transition hover:bg-[var(--secondary)] ${
                    selectedAgentId === row.id ? 'bg-[var(--selected-soft)]' : ''
                  }`}>
                  <Mascot color={row.color} status={row.status} pixel={2.4} />
                  <span className="flex items-center gap-1 text-[11px] font-semibold text-[var(--foreground)]"><StatusDot status={row.status} />{code}</span>
                </button>
              </li>
            );
          })}
        </ul>
      </div>
    );
  }

  // M: cây đội ngũ.
  const renderRow = (row: AgentRow, depth: number): React.ReactNode => (
    <li key={row.id}>
      <button type="button" onClick={() => onSelectAgent(row.id)} aria-pressed={selectedAgentId === row.id}
        className={`flex w-full items-center gap-2.5 rounded-lg py-1.5 pr-2 text-left transition hover:bg-[var(--secondary)] ${
          selectedAgentId === row.id ? 'bg-[var(--selected-soft)]' : ''
        }`}
        style={{ paddingLeft: depth > 0 ? 0 : 8 }}>
        {depth > 0 && <span className="h-px w-3 flex-none bg-[var(--border)]" aria-hidden />}
        <Mascot color={row.color} status={row.status} pixel={1.8} />
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[13px] font-medium text-[var(--foreground)]">{row.name}</span>
          {row.description && <span className="block truncate text-[11px] text-[var(--muted-foreground)]" title={row.description}>{row.description}</span>}
        </span>
        <span className="flex flex-none items-center gap-1 text-[11px] text-[var(--muted-foreground)]">
          <StatusDot status={row.status} />{t(AGENT_STATUS_VIEW[row.status].labelKey)}
        </span>
      </button>
      {row.children.length > 0 && (
        // Đường dọc nối các agent được giao việc, thẳng hàng với tâm mascot của agent giao.
        <ul className="ml-[26px] space-y-0.5 border-l border-[var(--border)]">
          {row.children.map((child) => renderRow(child, depth + 1))}
        </ul>
      )}
    </li>
  );
  return <ul className="space-y-0.5">{roots.map((row) => renderRow(row, 0))}</ul>;
}
