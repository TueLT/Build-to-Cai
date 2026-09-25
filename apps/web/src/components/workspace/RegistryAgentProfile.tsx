import React, { useState } from 'react';
import { getAgentConfiguration, type TaskView } from '../../api/client';
import { TARGET_AGENTS } from '../../api/identities';
import { useApiResource } from '../../api/useApiResource';
import { useAgentHierarchy } from '../../api/useAgentHierarchy';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { CaiMascot } from '../common/CaiMascot';
import { MorphIcon } from '../common/MorphIcon';
import { MessageSquare, Plug, Settings, X } from 'lucide';
import { TASK_STATUS_LABEL, TASK_STATUS_TONE } from './apiLabels';
import { AGENT_STATUS_VIEW, agentMascotColor, type DiagramAgentStatus } from './MultiAgentArchitectureDiagram';
import { RoutinePanel } from './RoutinePanel';

const OPEN_STATUSES: TaskView['status'][] = ['open', 'in_progress', 'waiting'];

/** Trạng thái agent suy từ task thật mà agent là assignee: có task chạy → working, chờ/chưa nhận → waiting. */
export function agentStatusFromTasks(agentId: string, tasks: TaskView[]): DiagramAgentStatus {
  const mine = tasks.filter((task) => task.assignee_ref === agentId);
  if (mine.some((task) => task.status === 'in_progress')) return 'working';
  if (mine.some((task) => task.status === 'waiting' || task.status === 'open')) return 'waiting';
  return 'idle';
}

/**
 * Hồ sơ agent THẬT trong Inspector: registry (tên, vai trò, mô tả, coordinator/specialist), quan hệ
 * giao việc, model/skill/tool từ cấu hình đang áp dụng và task thật có assignee là agent này.
 */
export function RegistryAgentProfile({
  agentId, devUser, tasks, onClose, onSelectAgent, onSelectTask, onStartConversation, onConfigureAgent, onOpenConversation,
}: {
  agentId: string;
  devUser: string;
  tasks: TaskView[];
  onClose: () => void;
  onSelectAgent: (id: string) => void;
  onSelectTask: (task: TaskView) => void;
  onStartConversation?: (agentId: string) => void;
  onConfigureAgent?: () => void;
  onOpenConversation?: (id: string) => void;
}) {
  const [tab, setTab] = useState<'profile' | 'work' | 'routines'>('profile');
  const hierarchy = useAgentHierarchy(devUser);
  const config = useApiResource((signal) => getAgentConfiguration(agentId, { devUser, signal }), [agentId, devUser]);

  const summary = hierarchy.agents.find((agent) => agent.agent_id === agentId);
  const name = config.data?.name ?? summary?.name ?? agentId;
  const role = config.data?.role ?? summary?.role ?? '';
  const description = config.data?.description ?? summary?.description ?? '';
  const intro = description.trim() || role.trim();
  const delegationRole = config.data?.delegation_role ?? summary?.delegation_role;
  const nameOf = (id: string) => hierarchy.agents.find((agent) => agent.agent_id === id)?.name ?? id;
  const parentId = hierarchy.parentOf[agentId];
  const delegates = config.data?.delegate_agent_ids ?? [];
  const agentTasks = tasks.filter((task) => task.assignee_ref === agentId);
  const status = AGENT_STATUS_VIEW[agentStatusFromTasks(agentId, tasks)];
  const mascotColor = agentMascotColor(Math.max(0, hierarchy.agents.findIndex((agent) => agent.agent_id === agentId)));
  const runnable = TARGET_AGENTS.some((agent) => agent.id === agentId);
  const model = config.data ? (config.data.model_labels?.[config.data.model_ref] ?? config.data.model_ref) : null;

  return (
    <aside className="inspector" aria-label={`Hồ sơ agent ${name}`}>
      <div className="inspect-header flex items-center justify-between border-b border-[var(--border)] mb-4">
        <span className="text-xs font-semibold uppercase tracking-wider text-[var(--muted-foreground)]">Hồ sơ</span>
        <button type="button" onClick={onClose} className="icon-button" title="Đóng" aria-label="Đóng">
          <MorphIcon icon={X} size={16} />
        </button>
      </div>

      <div className="mb-3 flex items-center gap-3">
        <div className="flex h-11 w-11 flex-none items-center justify-center rounded-xl bg-[var(--secondary)]">
          <CaiMascot color={mascotColor} anim={status.anim} scale={2} />
        </div>
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-base font-semibold leading-tight">{name}</h2>
        </div>
      </div>

      <div className="tabs mb-4">
        <button type="button" onClick={() => setTab('profile')} className={`tab ${tab === 'profile' ? 'active' : ''}`}>Hồ sơ</button>
        <button type="button" onClick={() => setTab('work')} className={`tab ${tab === 'work' ? 'active' : ''}`}>Công việc ({agentTasks.length})</button>
        <button type="button" onClick={() => setTab('routines')} className={`tab ${tab === 'routines' ? 'active' : ''}`}>Routine</button>
      </div>

      {tab === 'profile' && (
        <div className="space-y-4 text-xs">
          {(config.loading || hierarchy.loading) && <ApiLoading label="Đang đọc cấu hình agent…" />}
          {config.error && <ApiErrorBanner error={config.error} onRetry={config.reload} />}
          {/* Seed hiện để trống description; câu giới thiệu thật nằm ở role nên dùng làm dự phòng. */}
          <section aria-label="Giới thiệu">
            <h3 className="mb-1.5 text-xs font-semibold text-[var(--muted-foreground)]">Giới thiệu</h3>
            {intro ? (
              <p className="leading-relaxed text-[var(--foreground)]">{intro}</p>
            ) : (
              <p className="text-[var(--muted-foreground)]">Chưa có mô tả. Có thể bổ sung ở Cấu hình agent.</p>
            )}
          </section>

          <dl className="property-list">
            <dt>Trạng thái</dt>
            <dd>
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full" style={{ background: status.dot }} />
                <span>{status.label}</span>
              </span>
            </dd>

            <dt>Vai trò</dt>
            <dd><span className="badge">{delegationRole === 'coordinator' ? 'Coordinator' : 'Specialist'}</span></dd>

            <dt>Nhận việc từ</dt>
            <dd>
              {parentId ? (
                <button type="button" onClick={() => onSelectAgent(parentId)} className="py-0.5 text-[var(--blue)] hover:underline">
                  {nameOf(parentId)}
                </button>
              ) : runnable ? 'Người dùng giao trực tiếp' : '—'}
            </dd>

            {delegates.length > 0 && (
              <>
                <dt>Giao việc cho</dt>
                <dd className="flex flex-col items-start gap-0.5">
                  {delegates.map((id) => (
                    <button key={id} type="button" onClick={() => onSelectAgent(id)} className="py-0.5 text-left text-[var(--blue)] hover:underline">
                      {nameOf(id)}
                    </button>
                  ))}
                </dd>
              </>
            )}

            {model && (
              <>
                <dt>Model</dt>
                <dd className="mono break-all">{model}</dd>
              </>
            )}

            {config.data && (
              <>
                <dt>Skills</dt>
                <dd className="flex flex-wrap gap-1">
                  {config.data.skill_ids.length
                    ? config.data.skill_ids.map((skill) => <span key={skill} className="badge">{skill}</span>)
                    : <span className="text-[var(--muted-foreground)]">Chưa gán</span>}
                </dd>

                <dt>Cấu hình</dt>
                <dd>{config.data.applied_revision ? `Revision v${config.data.applied_revision}` : 'Bản seed'}</dd>
              </>
            )}
          </dl>

          {config.data && (
            <div className="border-t border-[var(--border)] pt-4">
              <h3 className="mb-2 text-xs font-semibold text-[var(--muted-foreground)]">Tools khả dụng</h3>
              {config.data.tool_ids.length ? (
                <div className="space-y-2">
                  {config.data.tool_ids.map((tool) => (
                    <div key={tool} className="flex items-center gap-2 text-xs">
                      <MorphIcon icon={Plug} size={14} className="text-[var(--muted-foreground)]" />
                      <span className="mono break-all">{tool}</span>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-[var(--muted-foreground)]">Chưa gán tool trực tiếp.</p>
              )}
            </div>
          )}

          <div className="grid gap-2 pt-2">
            <button
              type="button"
              className="btn w-full"
              disabled={!runnable || !onStartConversation}
              onClick={() => onStartConversation?.(agentId)}
              title={runnable ? undefined : 'Specialist nhận việc qua coordinator, không mở hội thoại trực tiếp.'}
            >
              <MorphIcon icon={MessageSquare} size={14} />
              Mở hội thoại
            </button>
            {!runnable && (
              <p className="text-[11px] text-[var(--muted-foreground)]">Specialist nhận việc qua coordinator, không giao trực tiếp.</p>
            )}
            <button type="button" className="btn ghost w-full" disabled={!onConfigureAgent} onClick={onConfigureAgent}>
              <MorphIcon icon={Settings} size={14} />
              Cấu hình agent
            </button>
          </div>
        </div>
      )}

      {tab === 'work' && (
        <div className="space-y-3">
          {agentTasks.length ? agentTasks.map((task) => (
            <button key={task.task_id} type="button" onClick={() => onSelectTask(task)} className="inspect-task text-left">
              <span className={`status ${TASK_STATUS_TONE[task.status]}`}>
                <span className="dot" />
                <span>{TASK_STATUS_LABEL[task.status]}</span>
              </span>
              <strong className="text-xs">{task.objective}</strong>
            </button>
          )) : (
            <p className="text-xs text-[var(--muted-foreground)]">
              Chưa có task nào giao cho agent này. Việc coordinator giao cho specialist là run nội bộ, không tạo task.
            </p>
          )}
          {agentTasks.some((task) => OPEN_STATUSES.includes(task.status)) && (
            <p className="text-[11px] text-[var(--muted-foreground)]">Bấm một task để xem chi tiết.</p>
          )}
        </div>
      )}

      {tab === 'routines' && onOpenConversation && (
        <RoutinePanel devUser={devUser} onOpenConversation={onOpenConversation} />
      )}
    </aside>
  );
}
