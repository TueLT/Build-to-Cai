import React, { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  ApiError,
  type ConversationView,
  type NotificationView,
  type TaskStatus,
  type TaskView,
} from '../../api/client';
import { useAgentHierarchy } from '../../api/useAgentHierarchy';
import { useDirectory } from '../../api/useDirectory';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { ChatComposer } from '../common/ChatComposer';
import { Dropdown } from '../common/Dropdown';
import { LoadingRegion, SkeletonList } from '../common/Loading';
import { MorphIcon } from '../common/MorphIcon';
import { AlertCircle, ArrowRight, ArrowUp, Bell, ChevronDown, MessageSquare, Pause } from 'lucide';
import { MultiAgentArchitectureDiagram, agentMascotColor, type DiagramAgent } from './MultiAgentArchitectureDiagram';
import { taskStatusLabel, TASK_STATUS_TONE } from './apiLabels';
import { previewText } from './displayText';
import { useHumanizeRefs, useRefDisplay } from './identityDisplay';
import { useSkillSlashMenu, type LoadSkills } from './SkillSlashMenu';
import { agentStatus } from './RegistryAgentProfile';
import { useAgentActivity } from '../../api/useAgentActivity';
import { usePausedSinceLabel } from './pausedSince';
import { notificationKindKey } from './NotificationBell';
import { dateOptions } from '../../lib/locale';

/**
 * Workspace "trung tâm điều hành" (khôi phục layout PR #55): công việc cần xử lý, sơ đồ agent theo
 * Template hiện hành, hội thoại gần đây và ô giao việc. Chỉ dùng dữ liệu API đang có (task, thông báo,
 * hội thoại, agent); chưa có metric nghiệp vụ, mốc thời gian task hay run tree trên task.
 */
export interface WorkspaceViewProps {
  devUser: string;
  /** Tên hiển thị của người đang đăng nhập, dùng cho lời chào. */
  userName: string;
  tasks: TaskView[];
  tasksLoading: boolean;
  tasksError: ApiError | null;
  onReloadTasks: () => void;
  notifications: NotificationView[];
  notificationsLoading: boolean;
  notificationsError: ApiError | null;
  onReloadNotifications: () => void;
  onOpenNotificationTarget: (notification: NotificationView) => void;
  onMarkNotificationRead: (id: string) => void;
  conversations: ConversationView[];
  /** Danh sách hội thoại đang tải lần đầu: widget "gần đây" hiện đang tải thay cho "Chưa có…". */
  conversationsLoading?: boolean;
  onOpenConversation: (conversationId: string) => void;
  onSelectTask: (task: TaskView) => void;
  onViewAllTasks: () => void;
  targetAgentId: string;
  onChangeTargetAgent: (id: string) => void;
  onAssignWork: (prompt: string) => void;
  sending: boolean;
  loadSkills?: LoadSkills;
  /** Agent đang mở hồ sơ ở Inspector (chọn trên sơ đồ phân cấp). */
  selectedAgentId: string | null;
  onSelectAgent: (agentId: string) => void;
}

const STATUS_ORDER: TaskStatus[] = ['in_progress', 'waiting', 'open', 'failed', 'cancelled', 'completed'];
const TASK_LIMIT = 8;

/** Khóa i18n cho nhãn và nút hành động của từng loại thông báo. */
function notificationKey(kind: string): string | null {
  if (kind.startsWith('approval')) return 'approval';
  if (kind === 'access.requested') return 'access';
  if (kind === 'routine.alert') return 'routine';
  if (kind === 'task.assigned') return 'taskAssigned';
  return null;
}

function Card({ title, icon, action, children }: { title: string; icon?: typeof Bell; action?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section aria-label={title} className="rounded-xl border border-[var(--border)] bg-[var(--card)]">
      <header className="flex items-center justify-between gap-2 px-4 pb-2 pt-3.5">
        <h2 className="flex items-center gap-2 text-sm font-semibold text-[var(--foreground)]">
          {icon && <MorphIcon icon={icon} size={15} className="text-[var(--muted-foreground)]" />}
          {title}
        </h2>
        {action}
      </header>
      <div className="px-4 pb-4">{children}</div>
    </section>
  );
}

function Empty({ children }: { children: React.ReactNode }) {
  return <p className="py-2 text-xs text-[var(--muted-foreground)]">{children}</p>;
}

export const WorkspaceView: React.FC<WorkspaceViewProps> = (props) => {
  const {
    devUser, userName, tasks, tasksLoading, tasksError, onReloadTasks,
    notifications, notificationsLoading, notificationsError, onReloadNotifications,
    onOpenNotificationTarget, onMarkNotificationRead, conversations, conversationsLoading = false, onOpenConversation,
    onSelectTask, onViewAllTasks, targetAgentId, onChangeTargetAgent, onAssignWork, sending, loadSkills,
    selectedAgentId, onSelectAgent,
  } = props;
  const { t, i18n } = useTranslation();
  const pausedSince = usePausedSinceLabel();
  const refDisplay = useRefDisplay();
  const humanize = useHumanizeRefs();
  const { agents, agentsLoading } = useDirectory();
  const [prompt, setPrompt] = useState('');
  const [scope, setScope] = useState<'all' | 'mine' | 'assigned'>('all');
  const [tab, setTab] = useState<'action' | 'all' | null>(null);
  const slash = useSkillSlashMenu({ value: prompt, setValue: setPrompt, agentId: targetAgentId, loadSkills });

  // Danh bạ agent chưa về (hoặc org chưa có agent): chưa biết giao cho ai, nên giữ nút gửi thay vì báo lỗi `no_target_agent`.
  const canSend = Boolean(prompt.trim()) && !sending && Boolean(targetAgentId);
  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    if (!canSend) return;
    onAssignWork(prompt.trim());
    setPrompt('');
  };

  // --- Cần bạn xử lý: thông báo chưa đọc + task đang chờ chưa có thông báo tương ứng. ---
  const unread = notifications.filter((item) => !item.read_at);
  const notifiedTargets = new Set(unread.map((item) => item.target_ref));
  // Spec 045 (02/10/2026): request tạm dừng không hết hạn và chờ chính người dùng tiếp tục/hủy → luôn nằm ở "Cần xử lý".
  const pausedConversations = conversations.filter((item) => item.paused_at);
  const pausedAtOf = new Map(pausedConversations.map((item) => [item.conversation_id, item.paused_at!]));
  const waitingTasks = tasks.filter((task) => task.status === 'waiting' && !notifiedTargets.has(task.task_id)
    && !(task.conversation_id && pausedAtOf.has(task.conversation_id)));
  const actionCount = unread.length + waitingTasks.length + pausedConversations.length;
  // Người dùng chưa chọn tab thì mở "Cần xử lý" khi có việc chờ, không thì "Tất cả công việc".
  const activeTab = tab ?? (actionCount > 0 ? 'action' : 'all');

  // --- Công việc ---
  const visibleTasks = useMemo(() => {
    return tasks
      .filter((task) => scope === 'all'
        || (scope === 'mine' ? task.requester_ref === devUser : task.assignee_ref === devUser))
      .sort((a, b) => STATUS_ORDER.indexOf(a.status) - STATUS_ORDER.indexOf(b.status));
  }, [tasks, scope, devUser]);

  const locale = i18n.language === 'en' ? 'en-US' : 'vi-VN';
  const today = new Date().toLocaleDateString(locale, dateOptions({ weekday: 'long', day: 'numeric', month: 'numeric', year: 'numeric' }));

  return (
    <div className="flex h-full flex-col overflow-y-auto bg-[var(--background)] px-4 pt-6 sm:px-6">
      <div className="mx-auto w-full max-w-6xl flex-1 space-y-5">
        {/* Lời chào */}
        <section aria-label={t('workspace.greetingLabel')}>
          <div className="flex flex-wrap items-end justify-between gap-2">
            <div>
              <p className="text-xs capitalize text-[var(--muted-foreground)]">{today}</p>
              <h1 className="text-xl font-semibold tracking-tight text-[var(--foreground)]">{t('workspace.greeting', { name: userName })}</h1>
            </div>
          </div>
        </section>

        <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_320px]">
          <div className="min-w-0 space-y-5">
            <Card
              title={t('workspace.tasksTitle')}
              action={
                <div className="flex items-center gap-1" role="tablist" aria-label={t('workspace.viewModeLabel')}>
                  {([
                    ['action', `${t('workspace.tabAction')}${actionCount ? ` (${actionCount})` : ''}`],
                    ['all', t('workspace.tabAll')],
                  ] as const).map(([value, label]) => (
                    <button
                      key={value}
                      type="button"
                      role="tab"
                      aria-selected={activeTab === value}
                      onClick={() => setTab(value)}
                      className={`rounded-md px-2.5 py-1 text-xs font-medium transition ${
                        activeTab === value ? 'bg-[var(--secondary)] text-[var(--foreground)]' : 'text-[var(--muted-foreground)] hover:text-[var(--foreground)]'
                      }`}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              }
            >
              {activeTab === 'action' ? (
                <div role="tabpanel" aria-label={t('workspace.tabAction')} className="tab-panel">
                  {notificationsError && <ApiErrorBanner error={notificationsError} onRetry={onReloadNotifications} />}
                  {notificationsLoading && <LoadingRegion loading label={t('workspace.notificationsLoading')}
                    skeleton={<SkeletonList rows={3} lines={2} className="divide-y divide-[var(--border)]" rowClassName="py-2.5" />} />}
                  {!notificationsLoading && !notificationsError && actionCount === 0 && (
                    <Empty>{t('workspace.noActionItems')}</Empty>
                  )}
                  <ul className="divide-y divide-[var(--border)]">
                    {pausedConversations.map((item) => (
                      <li key={`paused:${item.conversation_id}`} className="flex items-center gap-3 py-2.5">
                        <MorphIcon icon={Pause} size={16} className="flex-none text-[var(--amber)]" />
                        <div className="min-w-0 flex-1">
                          <div className="truncate text-xs font-medium text-[var(--foreground)]" title={previewText(item.title, Infinity) || undefined}>
                            {previewText(item.title) || refDisplay(item.target_agent_id).label}
                          </div>
                          <div className="text-xs font-medium text-[var(--amber)]">{pausedSince(item.paused_at!)}</div>
                        </div>
                        <button type="button" className="btn primary !h-7 text-xs" onClick={() => onOpenConversation(item.conversation_id)}>
                          {t('workspace.openChat')}
                        </button>
                      </li>
                    ))}
                    {unread.map((item) => {
                      const key = notificationKey(item.kind);
                      return (
                        <li key={item.notification_id} className="flex items-center gap-3 py-2.5">
                          <MorphIcon icon={AlertCircle} size={16} className="flex-none text-[var(--amber)]" />
                          <div className="min-w-0 flex-1">
                            <div className="truncate text-xs font-medium text-[var(--foreground)]" title={previewText(humanize(item.summary), Infinity)}>
                              {previewText(humanize(item.summary))}
                            </div>
                            <div className="text-xs text-[var(--muted-foreground)]">
                              {t(key ? `workspace.notification.${key}.label` : notificationKindKey(item.kind))}
                            </div>
                          </div>
                          <button type="button" className="btn ghost !h-7 text-xs" onClick={() => onMarkNotificationRead(item.notification_id)}>
                            {t('workspace.markRead')}
                          </button>
                          <button type="button" className="btn primary !h-7 text-xs" onClick={() => onOpenNotificationTarget(item)}>
                            {key ? t(`workspace.notification.${key}.action`) : t('workspace.notification.open')}
                          </button>
                        </li>
                      );
                    })}
                    {waitingTasks.map((task) => (
                      <li key={task.task_id} className="flex items-center gap-3 py-2.5">
                        <span className="status waiting flex-none"><span className="dot" /></span>
                        <div className="min-w-0 flex-1">
                          <div className="truncate text-xs font-medium text-[var(--foreground)]" title={previewText(task.objective, Infinity)}>
                            {previewText(task.objective)}
                          </div>
                          <div className="text-xs text-[var(--muted-foreground)]">
                            {t('workspace.waitingTask')} · {refDisplay(task.assignee_ref).label}
                          </div>
                        </div>
                        <button type="button" className="btn ghost !h-7 text-xs" onClick={() => onSelectTask(task)}>{t('workspace.view')}</button>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : (
                <div role="tabpanel" aria-label={t('workspace.tabAll')} className="tab-panel">
                  <div className="mb-1 flex flex-wrap items-center gap-2">
                    <div className="flex items-center gap-1" role="group" aria-label={t('workspace.scopeLabel')}>
                      {([
                        ['all', t('workspace.scopeAll')],
                        ['mine', t('workspace.scopeMine')],
                        ['assigned', t('workspace.scopeAssigned')],
                      ] as const).map(([value, label]) => (
                        <button
                          key={value}
                          type="button"
                          aria-pressed={scope === value}
                          onClick={() => setScope(value)}
                          className={`rounded-full border px-2.5 py-0.5 text-xs transition ${
                            scope === value
                              ? 'border-[var(--foreground)]/30 font-medium text-[var(--foreground)]'
                              : 'border-[var(--border)] text-[var(--muted-foreground)] hover:text-[var(--foreground)]'
                          }`}
                        >
                          {label}
                        </button>
                      ))}
                    </div>
                  </div>
                  {tasksError && <ApiErrorBanner error={tasksError} onRetry={onReloadTasks} />}
                  {tasksLoading && <LoadingRegion loading label={t('tasks.loading')}
                    skeleton={<SkeletonList rows={3} className="divide-y divide-[var(--border)]" rowClassName="py-3" />} />}
                  {!tasksLoading && !tasksError && visibleTasks.length === 0 && (
                    <Empty>{scope !== 'all' ? t('workspace.noTasksFiltered') : t('workspace.noTasks')}</Empty>
                  )}
                  <ul className="divide-y divide-[var(--border)]">
                    {visibleTasks.slice(0, TASK_LIMIT).map((task) => (
                      <li key={task.task_id} className="flex items-center gap-3 py-2.5">
                        <span className={`status ${TASK_STATUS_TONE[task.status]} w-24 flex-none`}>
                          <span className="dot" />
                          <span>{taskStatusLabel(task.status)}</span>
                        </span>
                        <button type="button" onClick={() => onSelectTask(task)} className="min-w-0 flex-1 text-left">
                          <div className="truncate text-xs font-medium text-[var(--foreground)] hover:underline"
                            title={previewText(task.objective, Infinity)}>{previewText(task.objective)}</div>
                          <div className="truncate text-xs text-[var(--muted-foreground)]">
                            {refDisplay(task.requester_ref).label} → {refDisplay(task.assignee_ref).label}
                            {task.conversation_id && pausedAtOf.has(task.conversation_id) && (
                              <span className="font-medium text-[var(--amber)]"> · {pausedSince(pausedAtOf.get(task.conversation_id)!)}</span>
                            )}
                          </div>
                        </button>
                        {task.conversation_id && (
                          <button type="button" className="btn ghost !h-7 flex-none text-xs" onClick={() => onOpenConversation(task.conversation_id!)}>
                            {t('workspace.openChat')}
                          </button>
                        )}
                      </li>
                    ))}
                  </ul>
                  <button type="button" onClick={onViewAllTasks} className="mt-2 link inline-flex items-center gap-1 text-xs font-medium">
                    {t('workspace.viewAllTasks')} <MorphIcon icon={ArrowRight} size={12} />
                  </button>
                </div>
              )}
            </Card>

            <HierarchySection devUser={devUser} tasks={tasks} selectedAgentId={selectedAgentId} onSelectAgent={onSelectAgent} />
          </div>

          <aside className="min-w-0 space-y-5">
            <Card title={t('workspace.recentConversations')} icon={MessageSquare}>
              {conversations.length === 0 ? (conversationsLoading
                ? <LoadingRegion loading label={t('nav.loadingConversations')}
                    skeleton={<SkeletonList rows={3} lines={2} className="space-y-0.5" rowClassName="px-1.5 py-1.5" />} />
                : <Empty>{t('workspace.noConversations')}</Empty>) : (
                <ul className="space-y-0.5">
                  {conversations.slice(0, 5).map((item) => (
                    <li key={item.conversation_id}>
                      <button
                        type="button"
                        onClick={() => onOpenConversation(item.conversation_id)}
                        className="flex w-full min-w-0 flex-col rounded-md px-1.5 py-1.5 text-left text-xs hover:bg-[var(--secondary)]"
                      >
                        {/* Spec 020: tiêu đề từ tin nhắn đầu; chưa có thì chỉ hiện agent. */}
                        <span className="w-full truncate text-[var(--foreground)]" title={previewText(item.title, Infinity) || undefined}>
                          {previewText(item.title) || refDisplay(item.target_agent_id).label}
                        </span>
                        {item.title && (
                          <span className="w-full truncate text-xs text-[var(--muted-foreground)]">
                            {refDisplay(item.target_agent_id).label}
                          </span>
                        )}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </aside>
        </div>
      </div>

      {/* Giao việc: dính đáy vùng cuộn để luôn dùng được; menu "/" mở lên trên. */}
      {/* Nền đặc, không backdrop-blur: lớp blur rộng cả bề ngang phải vẽ lại mỗi khi nội dung bên dưới đổi (sơ đồ agent có
          mascot chuyển động, cuộn trang) — tốn GPU mà gần như không thấy khác. */}
      <section aria-label={t('workspace.send')} className="sticky bottom-0 z-20 -mx-4 mt-5 border-t border-[var(--border)] bg-[var(--background)] px-4 pb-4 pt-3 sm:-mx-6 sm:px-6">
        <div className="mx-auto w-full max-w-6xl space-y-2">
          <div className="flex items-center gap-2 text-xs text-[var(--muted-foreground)]">
            <span>{t('workspace.assignTo')}</span>
            <Dropdown
              size="sm"
              placement="top"
              aria-label={t('workspace.assignTarget')}
              value={targetAgentId}
              onChange={onChangeTargetAgent}
              options={agents.map((agent) => ({ value: agent.agent_id, label: agent.name }))}
            />
            {!targetAgentId && (
              <span role="status">{agentsLoading ? t('workspace.loadingAgents') : t('workspace.noAgents')}</span>
            )}
          </div>
          <ChatComposer
            compact
            value={prompt}
            onChange={setPrompt}
            onSubmit={submit}
            onKeyDown={slash.onKeyDown}
            inputProps={slash.inputProps}
            popover={slash.menu}
            ariaLabel={t('workspace.composerLabel')}
            placeholder={t('workspace.assignPlaceholder')}
            dictation
            placeholderHints={[t('workspace.hintSlash')]}
            leading={<span className="flex h-7 w-7 flex-none items-center justify-center text-[var(--muted-foreground)]"><MorphIcon icon={MessageSquare} size={14} /></span>}
            trailing={
              <button
                type="submit"
                disabled={!canSend}
                aria-label={sending ? t('workspace.sending') : t('workspace.send')}
                aria-busy={sending || undefined}
                className="send-btn flex h-7 w-7 flex-none items-center justify-center rounded-full bg-[var(--foreground)] text-[var(--background)] hover:opacity-85 disabled:cursor-not-allowed disabled:opacity-30"
              >
                <MorphIcon icon={ArrowUp} size={14} />
              </button>
            }
          />
        </div>
      </section>
    </div>
  );
};

const HIERARCHY_OPEN_KEY = 'cai.workspace.hierarchyOpen';

/** Sơ đồ phân cấp agent theo Template hiện hành; thu gọn được, nhớ lựa chọn theo trình duyệt. */
/* Memo: ô soạn giao việc (`prompt`) nằm cùng WorkspaceView — không có memo thì mỗi phím gõ dựng lại cả sơ đồ agent. */
export const HierarchySection = React.memo(function HierarchySection({ devUser, tasks, selectedAgentId, onSelectAgent, bare = false }: {
  devUser: string;
  tasks: TaskView[];
  selectedAgentId: string | null;
  onSelectAgent: (id: string) => void;
  /** Bỏ tiêu đề thu gọn: dùng khi khung bên ngoài (widget của workspace Intelligent UI) đã có tiêu đề. */
  bare?: boolean;
}) {
  const { t } = useTranslation();
  const { agents, parentOf, delegationHidden, error, loading, reload } = useAgentHierarchy(devUser);
  const activity = useAgentActivity(devUser);
  const [storedOpen, setOpen] = useState(() => {
    try { return window.localStorage.getItem(HIERARCHY_OPEN_KEY) !== '0'; } catch { return true; }
  });
  const open = bare || storedOpen;
  const toggle = () => setOpen((value) => {
    try { window.localStorage.setItem(HIERARCHY_OPEN_KEY, value ? '0' : '1'); } catch { /* chỉ là tiện ích */ }
    return !value;
  });

  const diagramAgents: DiagramAgent[] = useMemo(() => agents.map((agent) => ({
    id: agent.agent_id,
    name: agent.name,
    role: agent.description,
    parentId: parentOf[agent.agent_id] ?? null,
    status: agentStatus(agent.agent_id, activity, tasks),
    color: agentMascotColor(agent.agent_id),
  })), [agents, parentOf, activity, tasks]);

  return (
    <section aria-label={t('workspace.hierarchy.title')} className="space-y-2">
      {!bare && <div className="flex items-center justify-between gap-2">
        <button type="button" aria-expanded={open} onClick={toggle} className="flex items-center gap-2 text-sm font-semibold text-[var(--foreground)]">
          {t('workspace.hierarchy.title')}
          <MorphIcon icon={ChevronDown} size={14} className={`text-[var(--muted-foreground)] transition-transform ${open ? '' : '-rotate-90'}`} />
        </button>
      </div>}
      {open && (
        <>
          {loading && !agents.length && <LoadingRegion loading label={t('workspace.hierarchy.loading')} />}
          {error && <ApiErrorBanner error={error} onRetry={reload} />}
          {!error && !(loading && !agents.length) && (
            <>
              {delegationHidden && <p className="px-1 text-xs text-[var(--muted-foreground)]">{t('workspace.hierarchy.delegationHidden')}</p>}
              <MultiAgentArchitectureDiagram
                agents={diagramAgents}
                selectedAgentId={selectedAgentId}
                onSelectAgent={onSelectAgent}
              />
            </>
          )}
        </>
      )}
    </section>
  );
});
