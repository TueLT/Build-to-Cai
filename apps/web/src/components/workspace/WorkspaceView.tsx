import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  ApiError, getApproval, type ApprovalView, type ConversationView, type NotificationView, type TaskView,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { ChatComposer } from '../common/ChatComposer';
import { Dropdown } from '../common/Dropdown';
import type { AgentOption } from '../../api/useDirectory';
import { MorphIcon } from '../common/MorphIcon';
import { ArrowRight, ChevronDown, Send, MessageSquare, ShieldCheck } from 'lucide';
import { useAgentHierarchy } from '../../api/useAgentHierarchy';
import { TASK_STATUS_LABEL, TASK_STATUS_TONE } from './apiLabels';
import { RefName, useRefDisplay } from './identityDisplay';
import { AssigneeKindBadge } from './TasksView';
import { MultiAgentArchitectureDiagram, agentMascotColor, type DiagramAgent } from './MultiAgentArchitectureDiagram';
import { agentStatusFromTasks } from './RegistryAgentProfile';

const OPEN_STATUSES: TaskView['status'][] = ['open', 'in_progress', 'waiting'];
const MAX_APPROVAL_LOOKUPS = 10;

/** Việc mở của tôi: được giao cho tôi hoặc do tôi yêu cầu, chưa kết thúc. */
export function myOpenTasks(tasks: TaskView[], devUser: string): TaskView[] {
  return tasks.filter((task) => OPEN_STATUSES.includes(task.status) &&
    (task.assignee_ref === devUser || task.requester_ref === devUser));
}

/**
 * Phê duyệt đang chờ: proposal từ notification `approval.requested`, đọc lại bằng GET /approvals/{id}
 * để chỉ giữ phiếu còn `pending` và chưa hết hạn (notification đã đọc không có nghĩa là đã duyệt).
 */
async function loadPendingApprovals(notifications: NotificationView[], devUser: string, signal: AbortSignal): Promise<ApprovalView[]> {
  const ids = [...new Set(notifications.filter((item) => item.kind === 'approval.requested').map((item) => item.target_ref))]
    .slice(0, MAX_APPROVAL_LOOKUPS);
  const views = await Promise.all(ids.map((id) => getApproval(id, { devUser, signal }).catch((cause: unknown) => {
    if (cause instanceof ApiError && ['forbidden', 'not_found'].includes(cause.kind)) return null;
    throw cause;
  })));
  const now = Date.now();
  return views.filter((view): view is ApprovalView =>
    view !== null && view.status === 'pending' && new Date(view.expires_at).getTime() > now);
}

interface WorkspaceViewProps {
  devUser: string;
  tasks: TaskView[];
  tasksLoading: boolean;
  tasksError: ApiError | null;
  onReloadTasks: () => void;
  notifications: NotificationView[];
  conversations: ConversationView[];
  conversationsLoading: boolean;
  sending: boolean;
  onSelectTask: (task: TaskView) => void;
  onViewAllTasks: () => void;
  onOpenApproval: (proposalId: string) => void;
  onOpenConversation: (conversation: ConversationView) => void;
  /** Giao việc cho agent đã chọn ở composer (mở hội thoại mới). */
  onAssignWork: (prompt: string, agentId: string) => void;
  /** Agent đích chọn được (GET /agents) và agent mặc định (đỉnh tuyến báo cáo). */
  agentOptions?: AgentOption[];
  defaultAgentId?: string;
  /** Agent đang mở hồ sơ ở Inspector (chọn trên sơ đồ phân cấp). */
  selectedAgentId: string | null;
  onSelectAgent: (agentId: string) => void;
}

function SectionHeader({ title, action }: { title: string; action?: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between px-1">
      <h2 className="text-sm font-bold tracking-tight text-[var(--foreground)] uppercase">{title}</h2>
      {action}
    </div>
  );
}

/**
 * Trang Không gian làm việc (Spec 011 §2.1): việc mở, phê duyệt đang chờ, hội thoại gần đây, và sơ đồ
 * phân cấp agent vẽ theo dữ liệu thật (giữ từ PR #55).
 */
export const WorkspaceView: React.FC<WorkspaceViewProps> = ({
  devUser, tasks, tasksLoading, tasksError, onReloadTasks, notifications, conversations, conversationsLoading,
  sending, onSelectTask, onViewAllTasks, onOpenApproval, onOpenConversation, onAssignWork, selectedAgentId, onSelectAgent,
  agentOptions = [], defaultAgentId = '',
}) => {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const [promptText, setPromptText] = useState('');
  // Agent nhận việc: người dùng chọn, chưa chọn (hoặc agent đã chọn không còn) thì dùng mặc định.
  const [chosenAgentId, setChosenAgentId] = useState('');
  const targetAgentId = agentOptions.some((agent) => agent.agent_id === chosenAgentId) ? chosenAgentId : defaultAgentId;
  const openTasks = myOpenTasks(tasks, devUser);
  const approvalKey = notifications.filter((item) => item.kind === 'approval.requested')
    .map((item) => `${item.notification_id}:${item.read_at ?? ''}`).join('|');
  const approvals = useApiResource((signal) => loadPendingApprovals(notifications, devUser, signal), [devUser, approvalKey]);
  const recent = conversations.slice(0, 5);

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    if (!promptText.trim() || sending || !targetAgentId) return;
    onAssignWork(promptText.trim(), targetAgentId);
    setPromptText('');
  };

  return (
    <div className="w-full h-full overflow-y-auto bg-[var(--background)] flex flex-col items-center p-3 sm:p-6 space-y-6 pb-28">
      <div className="w-full max-w-5xl space-y-2">
        {agentOptions.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 px-1 text-xs text-[var(--muted-foreground)]">
            <span>{t('workspace.targetAgent')}</span>
            <Dropdown
              aria-label={t('workspace.targetAgent')}
              size="sm"
              showCheckmark
              value={targetAgentId}
              onChange={setChosenAgentId}
              placeholder={t('workspace.chooseAgent')}
              options={agentOptions.map((agent) => ({ value: agent.agent_id, label: agent.name, sublabel: agent.agent_id }))}
            />
          </div>
        )}
        <ChatComposer
          id="workspace-chat-prompt"
          value={promptText}
          onChange={setPromptText}
          onSubmit={handleSubmit}
          ariaLabel={t('workspace.composerLabel')}
          placeholder={t('workspace.composerPlaceholder')}
          leading={
            <span className="flex h-8 w-8 flex-none items-center justify-center text-[var(--muted-foreground)]">
              <MorphIcon icon={MessageSquare} size={16} />
            </span>
          }
          trailing={
            <button
              type="submit"
              disabled={!promptText.trim() || sending || !targetAgentId}
              aria-label={t('workspace.send')}
              title={t('workspace.send')}
              className="flex h-9 w-9 flex-none items-center justify-center rounded-full bg-[var(--foreground)] text-[var(--background)] transition hover:opacity-85 disabled:cursor-not-allowed disabled:opacity-30"
            >
              <MorphIcon icon={Send} size={16} />
            </button>
          }
        />
      </div>

      <section className="w-full max-w-5xl space-y-3" aria-label={t('workspace.pendingApprovals')}>
        <SectionHeader title={t('workspace.pendingApprovals')} />
        {approvals.error && <ApiErrorBanner error={approvals.error} onRetry={approvals.reload} />}
        {approvals.loading && !approvals.data && <ApiLoading />}
        {approvals.data && (approvals.data.length ? (
          <ul className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {approvals.data.map((view) => (
              <li key={view.proposal_id} className="rounded-xl border border-[var(--border)] bg-[var(--card)] p-4 space-y-2">
                <div className="flex items-center gap-2">
                  <MorphIcon icon={ShieldCheck} size={14} className="text-[var(--amber)]" />
                  <span className="badge purple">{t(`approval.kind.${view.kind ?? 'effect'}`)}</span>
                </div>
                <p className="text-sm font-semibold leading-snug line-clamp-2">
                  {String((view.canonical_payload as { title?: unknown }).title ?? view.action)}
                </p>
                <p className="text-xs text-[var(--muted-foreground)]">{refDisplay(view.recipient_ref).label}</p>
                <button type="button" className="btn primary !h-7 text-xs" onClick={() => onOpenApproval(view.proposal_id)}>
                  {t('workspace.openApproval')}
                </button>
              </li>
            ))}
          </ul>
        ) : <p className="px-1 text-xs text-[var(--muted-foreground)]">{t('workspace.noApprovals')}</p>)}
      </section>

      <section className="w-full max-w-5xl space-y-3" aria-label={t('workspace.myOpenTasks')}>
        <SectionHeader title={t('workspace.myOpenTasks')} action={
          <button type="button" onClick={onViewAllTasks} className="text-xs font-medium text-[var(--blue)] flex items-center gap-1">
            <span>{t('common.viewAll')}</span>
            <MorphIcon icon={ArrowRight} size={13} />
          </button>
        } />
        {tasksError && <ApiErrorBanner error={tasksError} onRetry={onReloadTasks} />}
        {tasksLoading && <ApiLoading label={t('tasks.loading')} />}
        {!tasksLoading && !tasksError && (openTasks.length ? (
          <ul className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {openTasks.map((task) => (
              <li key={task.task_id}>
                <button type="button" onClick={() => onSelectTask(task)}
                  className="w-full text-left rounded-xl border border-[var(--border)] bg-[var(--card)] p-4 space-y-2 hover:border-[var(--blue)] transition-colors">
                  <span className="flex items-center justify-between gap-2">
                    <span className={`status ${TASK_STATUS_TONE[task.status]}`}><span className="dot" /><span>{TASK_STATUS_LABEL[task.status]}</span></span>
                    <span className="badge">{t(task.assignee_ref === devUser ? 'workspace.assignedToMe' : 'workspace.requestedByMe')}</span>
                  </span>
                  <span className="block text-sm font-semibold leading-snug line-clamp-2">{task.objective}</span>
                  <span className="flex items-center gap-2 text-xs text-[var(--muted-foreground)]">
                    <RefName refId={task.assignee_ref} />
                    <AssigneeKindBadge kind={task.assignee_kind} />
                  </span>
                </button>
              </li>
            ))}
          </ul>
        ) : <p className="px-1 text-xs text-[var(--muted-foreground)]">{t('workspace.noOpenTasks')}</p>)}
      </section>

      <section className="w-full max-w-5xl space-y-3" aria-label={t('workspace.recentConversations')}>
        <SectionHeader title={t('workspace.recentConversations')} />
        {conversationsLoading && !conversations.length && <ApiLoading />}
        {!conversationsLoading && !recent.length && <p className="px-1 text-xs text-[var(--muted-foreground)]">{t('workspace.noConversations')}</p>}
        {recent.length > 0 && (
          <ul className="divide-y divide-[var(--border)] rounded-xl border border-[var(--border)] bg-[var(--card)]">
            {recent.map((item) => (
              <li key={item.conversation_id}>
                <button type="button" onClick={() => onOpenConversation(item)}
                  className="flex w-full items-center gap-3 px-4 py-2.5 text-left text-xs hover:bg-[var(--secondary)]/60">
                  <MorphIcon icon={MessageSquare} size={14} className="text-[var(--muted-foreground)]" />
                  <span className="flex-1 font-medium">{refDisplay(item.target_agent_id).label}</span>
                  <span className="mono text-[var(--muted-foreground)]">{new Date(item.created_at).toLocaleString()}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      <HierarchySection devUser={devUser} tasks={tasks} selectedAgentId={selectedAgentId} onSelectAgent={onSelectAgent} />
    </div>
  );
};

const HIERARCHY_OPEN_KEY = 'cai.workspace.hierarchyOpen';

/** Sơ đồ phân cấp agent theo Template hiện hành; thu gọn được, nhớ lựa chọn theo trình duyệt. */
function HierarchySection({ devUser, tasks, selectedAgentId, onSelectAgent }: {
  devUser: string;
  tasks: TaskView[];
  selectedAgentId: string | null;
  onSelectAgent: (id: string) => void;
}) {
  const { t } = useTranslation();
  const { agents, parentOf, delegationHidden, error, loading, reload } = useAgentHierarchy(devUser);
  const [open, setOpen] = useState(() => {
    try { return window.localStorage.getItem(HIERARCHY_OPEN_KEY) !== '0'; } catch { return true; }
  });
  const toggle = () => setOpen((value) => {
    try { window.localStorage.setItem(HIERARCHY_OPEN_KEY, value ? '0' : '1'); } catch { /* chỉ là tiện ích */ }
    return !value;
  });

  const diagramAgents: DiagramAgent[] = agents.map((agent, index) => ({
    id: agent.agent_id,
    name: agent.name,
    role: agent.description,
    parentId: parentOf[agent.agent_id] ?? null,
    status: agentStatusFromTasks(agent.agent_id, tasks),
    color: agentMascotColor(index),
  }));

  return (
    <section className="w-full max-w-5xl space-y-3" aria-label={t('workspace.hierarchy.title')}>
      <SectionHeader title={t('workspace.hierarchy.title')} action={
        <button type="button" aria-expanded={open} aria-label={t('workspace.hierarchy.title')} onClick={toggle}
          className="text-[var(--muted-foreground)] hover:text-[var(--foreground)]">
          <MorphIcon icon={ChevronDown} size={14} className={`transition-transform ${open ? '' : '-rotate-90'}`} />
        </button>
      } />
      {open && (
        <>
          {loading && !agents.length && <ApiLoading label={t('workspace.hierarchy.loading')} />}
          {error && <ApiErrorBanner error={error} onRetry={reload} />}
          {!error && !(loading && !agents.length) && (
            <>
              {delegationHidden && <p className="px-1 text-xs text-[var(--muted-foreground)]">{t('workspace.hierarchy.delegationHidden')}</p>}
              <MultiAgentArchitectureDiagram agents={diagramAgents} selectedAgentId={selectedAgentId} onSelectAgent={onSelectAgent} />
            </>
          )}
        </>
      )}
    </section>
  );
}
