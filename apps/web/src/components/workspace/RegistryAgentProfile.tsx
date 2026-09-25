import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ApiError, getAgentConfiguration, type TaskView } from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { useAgentHierarchy } from '../../api/useAgentHierarchy';
import { useDirectory } from '../../api/useDirectory';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { CaiMascot } from '../common/CaiMascot';
import { MorphIcon } from '../common/MorphIcon';
import { MessageSquare, Plug, Settings, X } from 'lucide';
import { TASK_STATUS_LABEL, TASK_STATUS_TONE } from './apiLabels';
import { AGENT_STATUS_VIEW, agentMascotColor, type DiagramAgentStatus } from './MultiAgentArchitectureDiagram';
import { RefName } from './identityDisplay';
import { RoutinePanel } from './RoutinePanel';

/** Trạng thái agent suy từ task thật mà agent là assignee: có task chạy → working, chờ/chưa nhận → waiting. */
export function agentStatusFromTasks(agentId: string, tasks: TaskView[]): DiagramAgentStatus {
  const mine = tasks.filter((task) => task.assignee_ref === agentId);
  if (mine.some((task) => task.status === 'in_progress')) return 'working';
  if (mine.some((task) => task.status === 'waiting' || task.status === 'open')) return 'waiting';
  return 'idle';
}

/**
 * Hồ sơ agent mở từ sơ đồ phân cấp (PR #55): danh bạ (tên, mô tả, coordinator/specialist), quan hệ giao
 * việc, model/skill/tool từ cấu hình đang áp dụng và task thật có assignee là agent này.
 *
 * Cấu hình (`GET /agents/{id}/configuration`) chỉ đọc được khi có `agent.read` và môi trường mở config
 * editor; 403/404 thì dùng phần `agent` của hồ sơ member nếu API trả, không thì chỉ hiện danh bạ.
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
  onConfigureAgent?: (agentId: string) => void;
  onOpenConversation?: (id: string) => void;
}) {
  const { t } = useTranslation();
  const [tab, setTab] = useState<'profile' | 'work' | 'routines'>('profile');
  const directory = useDirectory();
  const hierarchy = useAgentHierarchy(devUser);
  const config = useApiResource((signal) => getAgentConfiguration(agentId, { devUser, signal }), [agentId, devUser]);
  const configDenied = config.error instanceof ApiError && ['forbidden', 'not_found'].includes(config.error.kind);

  const summary = hierarchy.agents.find((agent) => agent.agent_id === agentId);
  const memberEntry = directory.members.get(agentId);
  const details = memberEntry?.agent ?? null;
  const name = config.data?.name ?? summary?.name ?? memberEntry?.display_name ?? agentId;
  const intro = (config.data?.description || config.data?.role || summary?.description || memberEntry?.position || '').trim();
  const delegationRole = config.data?.delegation_role ?? details?.delegation_role ?? summary?.delegation_role;
  const parentId = hierarchy.parentOf[agentId];
  const delegates = config.data?.delegate_agent_ids ?? details?.delegate_ids ?? hierarchy.delegatesOf[agentId] ?? [];
  const agentTasks = tasks.filter((task) => task.assignee_ref === agentId);
  const status = AGENT_STATUS_VIEW[agentStatusFromTasks(agentId, tasks)];
  const mascotColor = agentMascotColor(Math.max(0, hierarchy.agents.findIndex((agent) => agent.agent_id === agentId)));
  const model = config.data
    ? (config.data.model_labels?.[config.data.model_ref] ?? config.data.model_ref)
    : details?.model_ref ?? null;
  const tools = config.data?.tool_ids ?? details?.tools ?? null;
  const agentLink = (id: string) => (
    <button key={id} type="button" onClick={() => onSelectAgent(id)} className="py-0.5 text-left text-[var(--blue)] hover:underline">
      <RefName refId={id} />
    </button>
  );

  return (
    <aside className="inspector" aria-label={`${t('inspector.profile')} ${name}`}>
      <div className="inspect-header flex items-center justify-between border-b border-[var(--border)] mb-4">
        <span className="text-xs font-semibold uppercase tracking-wider text-[var(--muted-foreground)]">{t('inspector.profile')}</span>
        <button type="button" onClick={onClose} className="icon-button" title={t('common.close')} aria-label={t('common.close')}>
          <MorphIcon icon={X} size={16} />
        </button>
      </div>

      <div className="mb-3 flex items-center gap-3">
        <div className="flex h-11 w-11 flex-none items-center justify-center rounded-xl bg-[var(--secondary)]">
          <CaiMascot color={mascotColor} anim={status.anim} scale={2} />
        </div>
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-base font-semibold leading-tight">{name}</h2>
          <p className="truncate text-xs text-[var(--muted-foreground)]">{agentId}</p>
        </div>
      </div>

      <div className="tabs mb-4" role="tablist">
        {(['profile', 'work', 'routines'] as const).map((item) => (
          <button key={item} type="button" role="tab" aria-selected={tab === item}
            onClick={() => setTab(item)} className={`tab ${tab === item ? 'active' : ''}`}>
            {item === 'work' ? `${t('inspector.work')} (${agentTasks.length})` : t(`inspector.${item}`)}
          </button>
        ))}
      </div>

      {tab === 'profile' && (
        <div className="space-y-4 text-xs">
          {(config.loading || hierarchy.loading) && <ApiLoading label={t('inspector.loadingConfig')} />}
          {config.error && !configDenied && <ApiErrorBanner error={config.error} onRetry={config.reload} />}
          <section aria-label={t('inspector.intro')}>
            <h3 className="mb-1.5 text-xs font-semibold text-[var(--muted-foreground)]">{t('inspector.intro')}</h3>
            <p className={intro ? 'leading-relaxed text-[var(--foreground)]' : 'text-[var(--muted-foreground)]'}>
              {intro || t('inspector.noIntro')}
            </p>
          </section>

          <dl className="property-list">
            <dt>{t('inspector.status')}</dt>
            <dd>
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full" style={{ background: status.dot }} />
                <span>{t(status.labelKey)}</span>
              </span>
            </dd>

            {delegationRole && (
              <>
                <dt>{t('inspector.delegationRole')}</dt>
                <dd><span className="badge">{delegationRole}</span></dd>
              </>
            )}

            <dt>{t('inspector.receivesFrom')}</dt>
            <dd>{parentId ? agentLink(parentId) : t('common.none')}</dd>

            {delegates.length > 0 && (
              <>
                <dt>{t('inspector.delegates')}</dt>
                <dd className="flex flex-col items-start gap-0.5">{delegates.map(agentLink)}</dd>
              </>
            )}

            {model && (
              <>
                <dt>{t('inspector.model')}</dt>
                <dd className="mono break-all">{model}</dd>
              </>
            )}

            {config.data && (
              <>
                <dt>{t('inspector.skills')}</dt>
                <dd className="flex flex-wrap gap-1">
                  {config.data.skill_ids.length
                    ? config.data.skill_ids.map((skill) => <span key={skill} className="badge">{skill}</span>)
                    : <span className="text-[var(--muted-foreground)]">{t('inspector.noSkills')}</span>}
                </dd>

                <dt>{t('inspector.revision')}</dt>
                <dd>{config.data.applied_revision
                  ? t('inspector.revisionApplied', { revision: config.data.applied_revision })
                  : t('inspector.revisionSeed')}</dd>
              </>
            )}
          </dl>

          {tools ? (
            <div className="border-t border-[var(--border)] pt-4">
              <h3 className="mb-2 text-xs font-semibold text-[var(--muted-foreground)]">{t('inspector.tools')}</h3>
              {tools.length ? (
                <div className="space-y-2">
                  {tools.map((tool) => (
                    <div key={tool} className="flex items-center gap-2 text-xs">
                      <MorphIcon icon={Plug} size={14} className="text-[var(--muted-foreground)]" />
                      <span className="mono break-all">{tool}</span>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-[var(--muted-foreground)]">{t('inspector.noDirectTools')}</p>
              )}
            </div>
          ) : (!config.loading && (
            <p className="text-[var(--muted-foreground)]">{t('inspector.noConfig')}</p>
          ))}

          <div className="grid gap-2 pt-2">
            {/* Backend quyết định agent nào mở hội thoại được; lỗi hiện ở vùng nội dung. */}
            <button type="button" className="btn w-full" disabled={!onStartConversation}
              onClick={() => onStartConversation?.(agentId)}>
              <MorphIcon icon={MessageSquare} size={14} />
              {t('inspector.openConversation')}
            </button>
            {config.data && onConfigureAgent && (
              <button type="button" className="btn ghost w-full" onClick={() => onConfigureAgent(agentId)}>
                <MorphIcon icon={Settings} size={14} />
                {t('inspector.configure')}
              </button>
            )}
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
            <p className="text-xs text-[var(--muted-foreground)]">{t('inspector.noAgentTasks')}</p>
          )}
        </div>
      )}

      {tab === 'routines' && onOpenConversation && (
        <RoutinePanel devUser={devUser} onOpenConversation={onOpenConversation} />
      )}
    </aside>
  );
}
