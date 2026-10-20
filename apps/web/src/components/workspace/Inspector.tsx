import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ApiError, getMember, TaskView } from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { LoadingRegion } from '../common/Loading';
import { MorphIcon } from '../common/MorphIcon';
import { TabPanel } from '../common/TabPanel';
import { X, Settings, MessageSquare } from 'lucide';
import { taskStatusLabel, TASK_STATUS_TONE } from './apiLabels';
import { previewText } from './displayText';
import { RefAvatar, RefName, useRefDisplay } from './identityDisplay';
import { RoutinePanel } from './RoutinePanel';
import { TaskEvidenceSection } from './TaskDetailPanel';
import { HumanResult, HumanTaskActions } from './HumanTaskActions';
import { Disclosure } from '../common/Disclosure';
import { AssigneeKindBadge } from './TasksView';
import { RegistryAgentProfile } from './RegistryAgentProfile';
import { MemberFormDialog, useMemberAdmin } from './MemberAdminParts';
import { useDirectory } from '../../api/useDirectory';
import { setWidgetLibrarySlot } from './intelligent/librarySlot';

interface InspectorProps {
  devUser: string;
  onOpenConversation: (id: string) => void;
  /** Mở hội thoại mới với agent (POST /conversations). */
  onStartAgentConversation: (agentId: string) => void;
  /** Sang trang Tác tử với agent này được chọn. */
  onConfigureAgent: (agentId: string) => void;
  /** Member đang xem (người hoặc agent) — hồ sơ đọc từ GET /members/{id}. */
  selectedMemberId: string | null;
  /** Task từ danh sách thật (GET /api/v1/tasks). */
  selectedTask: TaskView | null;
  /** Chi tiết đọc lại bằng GET /api/v1/tasks/{task_id}. */
  taskDetail: TaskView | null;
  taskDetailLoading: boolean;
  taskDetailError: ApiError | null;
  onReloadTaskDetail: () => void;
  /** Sau khi gửi kết quả/hủy human task: đọc lại task và danh sách. */
  onTaskChanged: () => void;
  onClose: () => void;
  onSelectMember: (id: string) => void;
  onSelectTask: (task: TaskView) => void;
  allTasks: TaskView[];
  /** Agent chọn trên sơ đồ phân cấp: hồ sơ theo cấu hình agent (RegistryAgentProfile). */
  registryAgentId?: string | null;
  onSelectRegistryAgent?: (id: string) => void;
  /** Workspace Intelligent UI (bản thử): không chọn gì khác thì panel là thư viện widget. */
  widgetLibrary?: boolean;
}

function Header({ title, tooltip, onClose, actions }: { title: string; tooltip?: string; onClose: () => void; actions?: React.ReactNode }) {
  const { t } = useTranslation();
  return (
    <div className="inspect-header flex items-center justify-between gap-2 border-b border-[var(--border)] mb-4">
      <span className="min-w-0 flex-1 truncate text-xs font-semibold uppercase tracking-wider text-[var(--muted-foreground)]" title={tooltip ?? title}>{title}</span>
      {actions}
      <button type="button" onClick={onClose} className="icon-button flex-none" title={t('common.close')} aria-label={t('common.close')}>
        <MorphIcon icon={X} size={16} />
      </button>
    </div>
  );
}

function TaskInspector({ task, devUser, loading, error, onReload, onChanged, onOpenConversation, onClose, onSelectMember }: {
  task: TaskView; devUser: string; loading: boolean; error: ApiError | null; onReload: () => void; onChanged: () => void;
  onOpenConversation: (id: string) => void; onClose: () => void; onSelectMember: (id: string) => void;
}) {
  const { t } = useTranslation();
  const personLabel = 'mb-1 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]';
  // Bố cục: header (mở hội thoại gốc, đóng) · tiêu đề + trạng thái · kết quả đã ghi · người giao/nhận (nhãn trên,
  // tên dưới để tên dài đọc trọn trong 320px) · nội dung bàn giao · chi tiết kỹ thuật thu gọn (mã task, version) ·
  // form gửi kết quả · thanh "Hủy việc…" dính đáy (HumanTaskActions trả fragment để thanh đó là con của khối dưới).
  return (
    // flex dọc + mt-auto ở thanh "Hủy việc…": nội dung ngắn thì thanh vẫn nằm sát đáy panel thay vì lơ lửng giữa.
    <aside className="inspector flex flex-col" aria-label={`Task ${task.task_id}`}>
      <Header
        title={t('tasks.title')}
        tooltip={task.task_id}
        onClose={onClose}
        actions={task.conversation_id && (
          <button type="button" className="icon-button flex-none" title={t('inspector.openSourceConversationHint')} aria-label={t('inspector.openSourceConversation')}
            onClick={() => onOpenConversation(task.conversation_id!)}>
            <MorphIcon icon={MessageSquare} size={16} />
          </button>
        )}
      />
      <div className="flex flex-1 flex-col gap-5">
        <div className="space-y-2">
          {/* Spec 097: tiêu đề là chữ đầy đủ không còn markdown (không cắt). */}
          <h2 className="text-base font-semibold leading-snug">{previewText(task.objective, Infinity)}</h2>
          <div className="flex flex-wrap items-center gap-1.5">
            <span className={`status ${TASK_STATUS_TONE[task.status]}`}><span className="dot" /><span>{taskStatusLabel(task.status)}</span></span>
            <AssigneeKindBadge kind={task.assignee_kind} />
          </div>
        </div>
        {loading && <LoadingRegion loading label={t('inspector.loadingTask')} />}
        {error && <ApiErrorBanner error={error} onRetry={onReload} />}

        {task.human_result && <HumanResult result={task.human_result} />}

        <div className="space-y-3 text-xs">
          <div>
            <p className={personLabel}>{t('tasks.columns.requester')}</p>
            <button type="button" className="max-w-full text-left hover:underline" onClick={() => onSelectMember(task.requester_ref)}>
              <RefName refId={task.requester_ref} />
            </button>
          </div>
          <div>
            <p className={personLabel}>{t('tasks.columns.assignee')}</p>
            <button type="button" className="max-w-full text-left hover:underline" onClick={() => onSelectMember(task.assignee_ref)}>
              <RefName refId={task.assignee_ref} />
            </button>
          </div>
        </div>

        {/* Nội dung bàn giao đã duyệt + bằng chứng nguồn (GET /tasks/{id}/detail); BE kiểm lại quyền mỗi lần đọc. */}
        <div className="border-t border-[var(--border)] pt-4">
          <TaskEvidenceSection taskId={task.task_id} devUser={devUser} />
        </div>

        <Disclosure label={t('inspector.technical')}>
          <dl className="grid grid-cols-[64px,1fr] items-start gap-x-3 gap-y-2 text-xs">
            <dt className="text-[var(--muted-foreground)]">{t('inspector.taskId')}</dt>
            <dd className="flex min-w-0 items-start gap-2">
              <span className="mono min-w-0 break-all">{task.task_id}</span>
              <CopyButton value={task.task_id} />
            </dd>
            <dt className="text-[var(--muted-foreground)]">Version</dt>
            <dd className="mono">v{task.version}</dd>
            {task.result_ref && (
              <>
                <dt className="text-[var(--muted-foreground)]">{t('inspector.result')}</dt>
                <dd className="mono break-all">{task.result_ref}</dd>
              </>
            )}
          </dl>
        </Disclosure>

        <HumanTaskActions key={`${task.task_id}:${task.version}`} task={task} devUser={devUser} onChanged={onChanged} showResult={false} />
      </div>
    </aside>
  );
}

/** Sao chép mã (task id…) để gửi người hỗ trợ tra log; clipboard bị chặn thì vẫn bôi đen chọn được ở cạnh. */
function CopyButton({ value }: { value: string }) {
  const { t } = useTranslation();
  const [copied, setCopied] = useState(false);
  const copy = () => {
    void navigator.clipboard?.writeText(value).then(() => {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    }).catch(() => {});
  };
  return (
    <button type="button" onClick={copy} className="flex-none text-xs font-medium link">
      {copied ? t('inspector.copied') : t('inspector.copy')}
    </button>
  );
}

function MemberInspector({ memberId, devUser, allTasks, onClose, onSelectMember, onSelectTask, onOpenConversation,
  onStartAgentConversation, onConfigureAgent }: {
  memberId: string; devUser: string; allTasks: TaskView[]; onClose: () => void; onSelectMember: (id: string) => void;
  onSelectTask: (task: TaskView) => void; onOpenConversation: (id: string) => void;
  onStartAgentConversation: (agentId: string) => void; onConfigureAgent: (agentId: string) => void;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const [tab, setTab] = useState<'profile' | 'work' | 'routines'>('profile');
  const member = useApiResource(
    (signal) => getMember(memberId, { devUser, signal }), [memberId, devUser], undefined, `member:${devUser}:${memberId}`
  );
  const view = member.data?.member_id === memberId ? member.data : null;
  const memberTasks = allTasks.filter((task) => task.assignee_ref === memberId);
  const display = refDisplay(memberId);
  // Spec 061: admin (có role.manage) sửa người/agent ngay trong hồ sơ; lưu thành Template version mới như màn Thành viên.
  const admin = useMemberAdmin(devUser);
  const directory = useDirectory();
  const [editing, setEditing] = useState(false);

  const refButton = (ref: string | null | undefined) => ref
    ? <button type="button" className="max-w-full hover:underline" onClick={() => onSelectMember(ref)}><RefName refId={ref} /></button>
    : t('common.none');

  return (
    <aside className="inspector" aria-label={`${t('inspector.profile')} ${view?.display_name ?? display.label}`}>
      <Header title={t('inspector.profile')} onClose={onClose} />

      <div className="flex items-center gap-3 mb-3">
        <RefAvatar refId={memberId} size="large" />
        <div className="min-w-0 flex-1">
          <h2 className="text-base font-semibold leading-tight truncate">{view?.display_name ?? display.label}</h2>
          <p className="text-xs text-[var(--muted-foreground)] truncate">{view?.position ?? memberId}</p>
        </div>
        {admin.canManage && view ? (
          <button type="button" className="btn flex-none" onClick={() => setEditing(true)}>{t('members.admin.edit')}</button>
        ) : null}
      </div>

      <div className="tabs mb-4" role="tablist">
        {(['profile', 'work', 'routines'] as const).map((item) => (
          <button key={item} type="button" role="tab" aria-selected={tab === item}
            onClick={() => setTab(item)} className={`tab ${tab === item ? 'active' : ''}`}>
            {item === 'work' ? `${t('inspector.work')} (${memberTasks.length})` : t(`inspector.${item}`)}
          </button>
        ))}
      </div>

      <TabPanel active={tab === 'profile'}>
        <div className="space-y-4 text-xs">
          {member.loading && <LoadingRegion loading label={t('inspector.loading')} />}
          {member.error && <ApiErrorBanner error={member.error} onRetry={member.reload} />}
          {view && (
            <>
              <dl className="property-list">
                <dt>{t('tasks.columns.kind')}</dt>
                <dd>{t(view.kind === 'agent' ? 'common.agent' : 'common.user')}</dd>
                <dt>{t('inspector.responsibilities')}</dt>
                <dd className="whitespace-pre-wrap">{view.responsibilities || t('common.none')}</dd>
                <dt>{t('inspector.roles')}</dt>
                <dd className="flex flex-wrap gap-1">
                  {view.role_ids.length ? view.role_ids.map((role) => <span key={role} className="badge mono">{role}</span>) : t('common.none')}
                </dd>
                <dt>{t('inspector.reportsTo')}</dt>
                <dd>{refButton(view.reports_to)}</dd>
                {view.kind === 'agent' && (
                  <>
                    <dt>{t('inspector.supervisor')}</dt>
                    <dd>{refButton(view.supervisor_ref)}</dd>
                  </>
                )}
                <dt>{t('inspector.availability')}</dt>
                <dd>
                  <span className={`badge ${view.availability === 'available' ? 'green' : ''}`}>
                    {t(view.availability === 'available' ? 'common.available' : 'common.unavailable')}
                  </span>
                </dd>
              </dl>

              {view.kind === 'agent' && (
                <section className="border-t border-[var(--border)] pt-4 space-y-2" aria-label={t('inspector.config')}>
                  <h3 className="text-xs font-semibold text-[var(--muted-foreground)]">{t('inspector.config')}</h3>
                  {view.agent ? (
                    <dl className="property-list">
                      <dt>{t('inspector.model')}</dt>
                      <dd className="mono">{view.agent.model_ref}</dd>
                      <dt>{t('inspector.tools')}</dt>
                      <dd className="flex flex-wrap gap-1">{view.agent.tools.length ? view.agent.tools.map((tool) => <span key={tool} className="badge mono">{tool}</span>) : t('common.none')}</dd>
                      <dt>{t('inspector.corpora')}</dt>
                      <dd className="flex flex-wrap gap-1">{view.agent.corpora.length ? view.agent.corpora.map((corpus) => <span key={corpus} className="badge mono">{corpus}</span>) : t('common.none')}</dd>
                      <dt>{t('inspector.effects')}</dt>
                      <dd className="flex flex-wrap gap-1">{view.agent.effects.length ? view.agent.effects.map((effect) => <span key={effect} className="badge mono">{effect}</span>) : t('common.none')}</dd>
                      <dt>{t('inspector.delegates')}</dt>
                      <dd className="space-y-1">{view.agent.delegate_ids.length ? view.agent.delegate_ids.map((id) => <div key={id}>{refButton(id)}</div>) : t('common.none')}</dd>
                      <dt>{t('inspector.instructions')}</dt>
                      <dd><pre className="whitespace-pre-wrap break-words text-xs leading-5">{view.agent.instructions}</pre></dd>
                    </dl>
                  ) : (
                    <p className="text-[var(--muted-foreground)]">{t('inspector.noConfig')}</p>
                  )}
                  <div className="grid gap-2 pt-2">
                    {/* Người không chạy được agent (`can_execute` của danh bạ) không có nút mở hội thoại. */}
                    {directory.agents.find((agent) => agent.agent_id === view.member_id)?.can_execute !== false && (
                      <button type="button" onClick={() => onStartAgentConversation(view.member_id)} className="btn w-full">
                        <MorphIcon icon={MessageSquare} size={14} />
                        {t('inspector.openConversation')}
                      </button>
                    )}
                    {view.agent && (
                      <button type="button" onClick={() => onConfigureAgent(view.member_id)} className="btn ghost w-full">
                        <MorphIcon icon={Settings} size={14} />
                        {t('inspector.configure')}
                      </button>
                    )}
                  </div>
                </section>
              )}
            </>
          )}
        </div>
      </TabPanel>

      <TabPanel active={tab === 'work'}>
        <div className="space-y-3">
          <h3 className="text-xs font-semibold text-[var(--muted-foreground)] uppercase tracking-wider">{t('inspector.tasksOf')}</h3>
          {memberTasks.length > 0 ? memberTasks.map((task) => (
            <button key={task.task_id} type="button" title={task.task_id} onClick={() => onSelectTask(task)} className="inspect-task text-left">
              <div className="flex items-start justify-between gap-2">
                <strong className="min-w-0 text-xs">{previewText(task.objective)}</strong>
                <span className={`status flex-none ${TASK_STATUS_TONE[task.status]}`}><span className="dot" /><span>{taskStatusLabel(task.status)}</span></span>
              </div>
            </button>
          )) : (
            <p className="text-xs text-[var(--muted-foreground)]">{t('inspector.noTasks')}</p>
          )}
        </div>
      </TabPanel>

      <TabPanel active={tab === 'routines'}>
        <RoutinePanel devUser={devUser} onOpenConversation={onOpenConversation} />
      </TabPanel>
      {editing && view ? (
        <MemberFormDialog devUser={devUser} admin={admin} members={directory.members} member={view}
          onClose={() => setEditing(false)} onSaved={() => { setEditing(false); admin.reload(); directory.reload(); member.reload(); }} />
      ) : null}
    </aside>
  );
}

/** Khung thư viện widget; nội dung do workspace render vào bằng portal (librarySlot.ts). */
function WidgetLibraryPanel({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation();
  return (
    <aside className="inspector flex flex-col" aria-label={t('intelligentWs.library')}>
      <Header title={t('intelligentWs.library')} onClose={onClose} />
      <div ref={setWidgetLibrarySlot} className="min-h-0 flex-1" />
    </aside>
  );
}

/** Panel phải: chi tiết task (ưu tiên), hồ sơ agent từ sơ đồ, hoặc hồ sơ member. Không có dữ liệu mô phỏng. */
export const Inspector: React.FC<InspectorProps> = (props) => {
  const { selectedTask, selectedMemberId, taskDetail } = props;
  if (selectedTask) {
    // Ưu tiên bản chi tiết vừa đọc lại; danh sách có thể đã cũ hơn một version.
    const task = taskDetail && taskDetail.task_id === selectedTask.task_id ? taskDetail : selectedTask;
    return (
      <TaskInspector task={task} devUser={props.devUser} loading={props.taskDetailLoading} error={props.taskDetailError}
        onReload={props.onReloadTaskDetail} onChanged={props.onTaskChanged} onOpenConversation={props.onOpenConversation}
        onClose={props.onClose} onSelectMember={props.onSelectMember} />
    );
  }
  if (props.registryAgentId) {
    return (
      <RegistryAgentProfile key={props.registryAgentId} agentId={props.registryAgentId} devUser={props.devUser}
        tasks={props.allTasks} onClose={props.onClose} onSelectAgent={(id) => props.onSelectRegistryAgent?.(id)}
        onSelectTask={props.onSelectTask} onStartConversation={props.onStartAgentConversation}
        onConfigureAgent={props.onConfigureAgent} onOpenConversation={props.onOpenConversation} />
    );
  }
  if (!selectedMemberId) return props.widgetLibrary ? <WidgetLibraryPanel onClose={props.onClose} /> : null;
  return (
    <MemberInspector key={selectedMemberId} memberId={selectedMemberId} devUser={props.devUser} allTasks={props.allTasks}
      onClose={props.onClose} onSelectMember={props.onSelectMember} onSelectTask={props.onSelectTask}
      onOpenConversation={props.onOpenConversation} onStartAgentConversation={props.onStartAgentConversation}
      onConfigureAgent={props.onConfigureAgent} />
  );
};
