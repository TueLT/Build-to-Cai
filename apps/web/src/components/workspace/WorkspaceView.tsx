import React, { useEffect, useMemo, useState } from 'react';
import {
  ApiError,
  type ConversationView as ConversationResource,
  type NotificationView,
  type TaskStatus,
  type TaskView,
} from '../../api/client';
import { TARGET_AGENTS } from '../../api/identities';
import type { Persona } from '../../types/cai-workspace';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { ChatComposer } from '../common/ChatComposer';
import { Dropdown } from '../common/Dropdown';
import { MorphIcon } from '../common/MorphIcon';
import { AlertCircle, ArrowRight, Bell, ChevronDown, MessageSquare, Network, Send } from 'lucide';
import { MultiAgentArchitectureDiagram, agentMascotColor, type DiagramAgent } from './MultiAgentArchitectureDiagram';
import { TASK_STATUS_LABEL, TASK_STATUS_TONE } from './apiLabels';
import { getRefDisplay } from './identityDisplay';
import { agentName } from './ActivityBlock';
import { useSkillSlashMenu, type LoadSkills } from './SkillSlashMenu';
import { useAgentHierarchy } from '../../api/useAgentHierarchy';
import { agentStatusFromTasks } from './RegistryAgentProfile';

/**
 * Workspace "trung tâm điều hành": công việc cần xử lý, sơ đồ agent theo registry, hội thoại gần đây
 * và ô giao việc. Chỉ dùng dữ liệu API đang có (task, thông báo, hội thoại, agent registry); chưa có
 * metric nghiệp vụ, mốc thời gian task hay run tree trên task nên các phần đó không xuất hiện ở đây.
 */
interface WorkspaceViewProps {
  devUser: string;
  currentPersona: Persona;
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
  conversations: ConversationResource[];
  onOpenConversation: (id: string) => void;
  onSelectTask: (task: TaskView) => void;
  onViewAllTasks: () => void;
  targetAgentId: string;
  onChangeTargetAgent: (id: string) => void;
  onAssignWork: (text: string) => void;
  sending: boolean;
  loadSkills?: LoadSkills;
  theme?: 'light' | 'dark';
  /** agent_id thật đang mở hồ sơ ở Inspector. */
  selectedAgentId: string | null;
  onSelectAgent: (id: string) => void;
}

const STATUS_ORDER: TaskStatus[] = ['in_progress', 'waiting', 'open', 'failed', 'cancelled', 'completed'];
const TASK_LIMIT = 8;

function notificationMeta(kind: string): { label: string; action: string } {
  if (kind.startsWith('approval')) return { label: 'Phiếu duyệt', action: 'Mở phiếu' };
  if (kind === 'access.requested') return { label: 'Yêu cầu quyền', action: 'Mở hội thoại' };
  if (kind === 'routine.alert') return { label: 'Cảnh báo routine', action: 'Mở hội thoại' };
  if (kind === 'task.assigned') return { label: 'Task được giao', action: 'Xem task' };
  return { label: kind, action: 'Mở' };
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
    devUser, currentPersona, tasks, tasksLoading, tasksError, onReloadTasks,
    notifications, notificationsLoading, notificationsError, onReloadNotifications,
    onOpenNotificationTarget, onMarkNotificationRead, conversations, onOpenConversation,
    onSelectTask, onViewAllTasks, targetAgentId, onChangeTargetAgent, onAssignWork, sending, loadSkills,
    theme, selectedAgentId, onSelectAgent,
  } = props;
  const [prompt, setPrompt] = useState('');
  const [scope, setScope] = useState<'all' | 'mine' | 'assigned'>('all');
  const [tab, setTab] = useState<'action' | 'all' | null>(null);
  const slash = useSkillSlashMenu({ value: prompt, setValue: setPrompt, agentId: targetAgentId, loadSkills });

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    if (!prompt.trim() || sending) return;
    onAssignWork(prompt.trim());
    setPrompt('');
  };

  // --- Cần bạn xử lý: thông báo chưa đọc + task đang chờ chưa có thông báo tương ứng. ---
  const unread = notifications.filter((item) => !item.read_at);
  const notifiedTargets = new Set(unread.map((item) => item.target_ref));
  const waitingTasks = tasks.filter((task) => task.status === 'waiting' && !notifiedTargets.has(task.task_id));
  const actionCount = unread.length + waitingTasks.length;
  // Người dùng chưa chọn tab thì mở "Cần xử lý" khi có việc chờ, không thì "Tất cả công việc".
  const activeTab = tab ?? (actionCount > 0 ? 'action' : 'all');

  // --- Công việc ---
  const visibleTasks = useMemo(() => {
    return tasks
      .filter((task) => scope === 'all'
        || (scope === 'mine' ? task.requester_ref === currentPersona.id : task.assignee_ref === currentPersona.id))
      .sort((a, b) => STATUS_ORDER.indexOf(a.status) - STATUS_ORDER.indexOf(b.status));
  }, [tasks, scope, currentPersona.id]);

  const today = new Date().toLocaleDateString('vi-VN', { weekday: 'long', day: 'numeric', month: 'numeric', year: 'numeric' });

  return (
    <div className="flex h-full flex-col overflow-y-auto bg-[var(--background)] px-4 pt-6 sm:px-6">
      <div className="mx-auto w-full max-w-6xl flex-1 space-y-5">
        {/* Lời chào */}
        <section aria-label="Lời chào">
          <div className="flex flex-wrap items-end justify-between gap-2">
            <div>
              <p className="text-xs capitalize text-[var(--muted-foreground)]">{today}</p>
              <h1 className="text-xl font-semibold tracking-tight text-[var(--foreground)]">Chào {currentPersona.full}</h1>
            </div>
          </div>
        </section>

        <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_320px]">
          <div className="min-w-0 space-y-5">
            <Card
              title="Công việc"
              action={
                <div className="flex items-center gap-1" role="tablist" aria-label="Chế độ xem công việc">
                  {([['action', `Cần xử lý${actionCount ? ` (${actionCount})` : ''}`], ['all', 'Tất cả công việc']] as const).map(([value, label]) => (
                    <button
                      key={value}
                      type="button"
                      role="tab"
                      aria-selected={activeTab === value}
                      onClick={() => setTab(value)}
                      className={`rounded-md px-2.5 py-1 text-xs transition ${
                        activeTab === value ? 'bg-[var(--secondary)] font-medium text-[var(--foreground)]' : 'text-[var(--muted-foreground)] hover:text-[var(--foreground)]'
                      }`}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              }
            >
              {activeTab === 'action' ? (
                <div role="tabpanel" aria-label="Cần xử lý">
                  {notificationsError && <ApiErrorBanner error={notificationsError} onRetry={onReloadNotifications} />}
                  {notificationsLoading && <ApiLoading label="Đang tải thông báo…" />}
                  {!notificationsLoading && !notificationsError && actionCount === 0 && (
                    <Empty>Không có việc nào đang chờ bạn.</Empty>
                  )}
                  <ul className="divide-y divide-[var(--border)]">
                    {unread.map((item) => {
                      const meta = notificationMeta(item.kind);
                      return (
                        <li key={item.notification_id} className="flex items-center gap-3 py-2.5">
                          <MorphIcon icon={AlertCircle} size={16} className="flex-none text-[var(--amber)]" />
                          <div className="min-w-0 flex-1">
                            <div className="truncate text-[13px] font-medium text-[var(--foreground)]">{item.summary}</div>
                            <div className="text-[11px] text-[var(--muted-foreground)]">{meta.label}</div>
                          </div>
                          <button type="button" className="btn ghost !h-7 text-xs" onClick={() => onMarkNotificationRead(item.notification_id)}>
                            Đã đọc
                          </button>
                          <button type="button" className="btn primary !h-7 text-xs" onClick={() => onOpenNotificationTarget(item)}>
                            {meta.action}
                          </button>
                        </li>
                      );
                    })}
                    {waitingTasks.map((task) => (
                      <li key={task.task_id} className="flex items-center gap-3 py-2.5">
                        <span className="status waiting flex-none"><span className="dot" /></span>
                        <div className="min-w-0 flex-1">
                          <div className="truncate text-[13px] font-medium text-[var(--foreground)]">{task.objective}</div>
                          <div className="text-[11px] text-[var(--muted-foreground)]">Task đang chờ · {getRefDisplay(task.assignee_ref).label}</div>
                        </div>
                        <button type="button" className="btn ghost !h-7 text-xs" onClick={() => onSelectTask(task)}>Xem</button>
                      </li>
                    ))}
                  </ul>
                  <button type="button" onClick={onReloadNotifications} className="mt-2 text-xs font-medium text-[var(--blue)]">
                    Tải lại
                  </button>
                </div>
              ) : (
                <div role="tabpanel" aria-label="Tất cả công việc">
                  <div className="mb-1 flex flex-wrap items-center gap-2">
                    <div className="flex items-center gap-1" role="group" aria-label="Phạm vi công việc">
                      {([['all', 'Tất cả'], ['mine', 'Tôi giao'], ['assigned', 'Giao cho tôi']] as const).map(([value, label]) => (
                        <button
                          key={value}
                          type="button"
                          aria-pressed={scope === value}
                          onClick={() => setScope(value)}
                          className={`rounded-full border px-2.5 py-0.5 text-[11px] transition ${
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
                  {tasksLoading && <ApiLoading label="Đang tải task…" />}
                  {!tasksLoading && !tasksError && visibleTasks.length === 0 && (
                    <Empty>{scope !== 'all' ? 'Không có task khớp bộ lọc.' : 'Chưa có task nào. Giao việc ở ô bên dưới để bắt đầu.'}</Empty>
                  )}
                  <ul className="divide-y divide-[var(--border)]">
                    {visibleTasks.slice(0, TASK_LIMIT).map((task) => (
                      <li key={task.task_id} className="flex items-center gap-3 py-2.5">
                        <span className={`status ${TASK_STATUS_TONE[task.status]} w-24 flex-none`}>
                          <span className="dot" />
                          <span>{TASK_STATUS_LABEL[task.status]}</span>
                        </span>
                        <button type="button" onClick={() => onSelectTask(task)} className="min-w-0 flex-1 text-left">
                          <div className="truncate text-[13px] font-medium text-[var(--foreground)] hover:text-[var(--blue)]">{task.objective}</div>
                          <div className="truncate text-[11px] text-[var(--muted-foreground)]">
                            {getRefDisplay(task.requester_ref).label} → {getRefDisplay(task.assignee_ref).label}
                          </div>
                        </button>
                        {task.conversation_id && (
                          <button type="button" className="btn ghost !h-7 flex-none text-xs" onClick={() => onOpenConversation(task.conversation_id!)}>
                            Mở chat
                          </button>
                        )}
                      </li>
                    ))}
                  </ul>
                  <button type="button" onClick={onViewAllTasks} className="mt-2 inline-flex items-center gap-1 text-xs font-medium text-[var(--blue)]">
                    Xem tất cả nhiệm vụ <MorphIcon icon={ArrowRight} size={12} />
                  </button>
                </div>
              )}
            </Card>

            <HierarchySection devUser={devUser} tasks={tasks} theme={theme} selectedAgentId={selectedAgentId} onSelectAgent={onSelectAgent} />
          </div>

          <aside className="min-w-0 space-y-5">
            <Card title="Hội thoại gần đây" icon={MessageSquare}>
              {conversations.length === 0 ? <Empty>Chưa có hội thoại.</Empty> : (
                <ul className="space-y-0.5">
                  {conversations.slice(0, 5).map((item) => (
                    <li key={item.conversation_id}>
                      <button
                        type="button"
                        onClick={() => onOpenConversation(item.conversation_id)}
                        className="flex w-full items-center justify-between gap-2 rounded-md px-1.5 py-1.5 text-left text-xs hover:bg-[var(--secondary)]"
                      >
                        <span className="truncate text-[var(--foreground)]">{agentName(item.target_agent_id)}</span>
                        <span className="flex-none text-[11px] text-[var(--muted-foreground)]">
                          {new Date(item.created_at).toLocaleDateString('vi-VN')}
                        </span>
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
      <section aria-label="Giao việc" className="sticky bottom-0 z-20 -mx-4 mt-5 border-t border-[var(--border)] bg-[var(--background)]/95 px-4 pb-4 pt-3 backdrop-blur sm:-mx-6 sm:px-6">
        <div className="mx-auto w-full max-w-6xl space-y-2">
              <div className="flex items-center gap-2 text-xs text-[var(--muted-foreground)]">
                <span>Giao cho</span>
                <Dropdown
                  size="sm"
                  aria-label="Agent nhận việc"
                  value={targetAgentId}
                  onChange={onChangeTargetAgent}
                  options={TARGET_AGENTS.map((agent) => ({ value: agent.id, label: agent.label }))}
                />
              </div>
              <div>
              <ChatComposer
                compact
                value={prompt}
                onChange={setPrompt}
                onSubmit={submit}
                onKeyDown={slash.onKeyDown}
                inputProps={slash.inputProps}
                popover={slash.menu}
                ariaLabel="Nội dung giao việc"
                placeholder='Mô tả công việc cần giao'
                leading={<span className="flex h-7 w-7 flex-none items-center justify-center text-[var(--muted-foreground)]"><MorphIcon icon={MessageSquare} size={14} /></span>}
                trailing={
                  <button
                    type="submit"
                    disabled={!prompt.trim() || sending}
                    aria-label={sending ? 'Đang gửi…' : 'Giao việc'}
                    className="flex h-7 w-7 flex-none items-center justify-center rounded-full bg-[var(--foreground)] text-[var(--background)] transition hover:opacity-85 disabled:cursor-not-allowed disabled:opacity-30"
                  >
                    <MorphIcon icon={Send} size={13} />
                  </button>
                }
              />
              </div>
        </div>
      </section>
    </div>
  );
};

const HIERARCHY_OPEN_KEY = 'cai.workspace.hierarchyOpen';

/** Sơ đồ phân cấp agent vẽ theo registry thật; thu gọn được, nhớ lựa chọn theo trình duyệt. */
function HierarchySection({ devUser, tasks, theme, selectedAgentId, onSelectAgent }: {
  devUser: string;
  tasks: TaskView[];
  theme?: 'light' | 'dark';
  selectedAgentId: string | null;
  onSelectAgent: (id: string) => void;
}) {
  const { agents, parentOf, error, loading, reload } = useAgentHierarchy(devUser);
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
    role: agent.role,
    parentId: parentOf[agent.agent_id] ?? null,
    status: agentStatusFromTasks(agent.agent_id, tasks),
    color: agentMascotColor(index),
  }));

  return (
    <section aria-label="Sơ đồ phân cấp agent" className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <button type="button" aria-expanded={open} onClick={toggle} className="flex items-center gap-2 text-sm font-semibold text-[var(--foreground)]">
          Sơ đồ phân cấp agent
          <MorphIcon icon={ChevronDown} size={14} className={`text-[var(--muted-foreground)] transition-transform ${open ? '' : '-rotate-90'}`} />
        </button>
      </div>
      {open && (
        <>
          {loading && <ApiLoading label="Đang tải agent…" />}
          {error && <ApiErrorBanner error={error} onRetry={reload} />}
          {!loading && !error && (
            <MultiAgentArchitectureDiagram
              agents={diagramAgents}
              selectedAgentId={selectedAgentId}
              onSelectAgent={onSelectAgent}
              theme={theme}
            />
          )}
        </>
      )}
    </section>
  );
}
