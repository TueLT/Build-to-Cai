import React from 'react';
import { useTranslation } from 'react-i18next';
import type { AgentThreadSummary, RunView, TaskView } from '../../api/client';
import { useRunActivity } from '../../api/useRunActivity';
import { TASK_STATUS_LABEL } from './apiLabels';
import { useRefDisplay } from './identityDisplay';
import { useHolderLabel } from './AgentThreads';
import { AgentRefAvatar } from './AgentAvatar';
import { MorphIcon } from '../common/MorphIcon';
import { AlertCircle, Check, ChevronDown, Eye, ShieldCheck, X } from 'lucide';
import { isHumanWait, isProviderWait, ProviderDownStatus } from './ProviderStatus';
import { descendantRuns } from './runTree';
import { liveStatusLine, runningChildLines } from './liveStatus';
import { PlanProgress, runTreeKey, useRunPlan } from './PlanCard';

export { descendantRuns } from './runTree';

type Tone = 'working' | 'done' | 'waiting' | 'failed' | 'idle';

function toneOf(run: RunView): Tone {
  if (run.status === 'succeeded') return 'done';
  if (run.status === 'failed' || run.status === 'cancelled') return 'failed';
  if (isProviderWait(run)) return 'working'; // Spec 051: chờ provider không phải chờ người
  if (run.status === 'waiting_human') return 'waiting';
  if (run.status === 'running' || run.status === 'waiting_children') return 'working';
  return 'idle';
}

function StatusIcon({ tone, size = 'sm' }: { tone: Tone; size?: 'sm' | 'md' }) {
  const box = size === 'md' ? 'h-4 w-4' : 'h-3.5 w-3.5';
  if (tone === 'working') {
    return <span aria-hidden="true" className={`${box} block flex-none animate-spin rounded-full border-2 border-[var(--blue)] border-t-transparent`} />;
  }
  if (tone === 'done') {
    return (
      <span aria-hidden="true" className={`${box} flex flex-none items-center justify-center rounded-full bg-[var(--green)] text-[var(--background)]`}>
        <MorphIcon icon={Check} size={size === 'md' ? 10 : 9} />
      </span>
    );
  }
  if (tone === 'waiting') return <MorphIcon icon={AlertCircle} size={size === 'md' ? 16 : 14} className="flex-none text-[var(--amber)]" />;
  if (tone === 'failed') {
    return (
      <span aria-hidden="true" className={`${box} flex flex-none items-center justify-center rounded-full bg-[var(--red)] text-[var(--background)]`}>
        <MorphIcon icon={X} size={9} />
      </span>
    );
  }
  return <span aria-hidden="true" className={`${box} block flex-none rounded-full border border-[var(--border)]`} />;
}

const CLOSED_TASK_STATUSES: TaskView['status'][] = ['completed', 'failed', 'cancelled'];

/**
 * Khối "hoạt động" của một đoạn trong yêu cầu (Spec 054 §3c: nằm theo dòng thời gian, ngay dưới mục mới nhất của tiến
 * trình; tạm dừng/chỉ dẫn mới tách thành khối mới): một dòng tóm tắt, mặc định thu gọn như khối suy nghĩ.
 *
 * - Dòng thu gọn (Spec 054 §3): khi cây đang chạy là mục đang chạy sâu nhất ("Bước 2/4 · A03: gọi export_rows …", từ
 *   dòng hoạt động + kế hoạch đã duyệt); chờ người thì nói chờ ai; chờ provider giữ hiển thị Spec 051; xong thì "đã làm
 *   việc với N agent".
 * - Mở ra là checklist: mỗi agent con đang chạy một dòng "{tên}: {việc đang làm}", các bước kế hoạch kèm trạng thái
 *   (Spec 042), các việc đã giao (Spec 037, `threadRows`, gồm việc giao trước kế hoạch: objective + câu đầu kết quả), run
 *   con chưa có trao đổi và `details` (dòng bước, tranh luận, sandbox). Spec 040: việc agent con giao tiếp chỉ hiện trong
 *   trao đổi của agent con.
 * - `current = false`: khối của đoạn đã kết thúc (trước chỉ dẫn của người dùng) — chỉ còn dòng tóm tắt tĩnh và các việc
 *   giao trong đoạn đó; mục cần hành động thuộc khối đang chạy.
 *
 * Mục cần người dùng hành động không bao giờ bị thu gọn: nút mở phiếu duyệt, việc giao cho người (human task,
 * `source_run_id`, mọi run trong cây) chưa xong, và `actions` (phân xử tranh luận, hủy yêu cầu đang chờ). Câu hỏi và
 * phiếu duyệt của agent con nằm ở luồng tin chính, không trong khối.
 */
export function ActivityBlock({
  rootRun, runs, onOpenApproval, tasks = [], onOpenTask, threads = [], threadRows, viewer, expanded, onToggle, details,
  actions, current = true,
}: {
  rootRun: RunView;
  runs: Record<string, RunView>;
  onOpenApproval: (proposalId: string) => void;
  /** Task viewer được xem; lọc theo `source_run_id` thuộc cây run này. */
  tasks?: TaskView[];
  onOpenTask?: (task: TaskView) => void;
  /** Spec 037: trao đổi cấp cao nhất (agent gốc giao) của request này; vẽ sẵn ở `threadRows`. */
  threads?: AgentThreadSummary[];
  threadRows?: React.ReactNode;
  /** Danh tính đang xem (để nói "chờ bạn…"). */
  viewer: string;
  expanded: boolean;
  onToggle: () => void;
  /** Chi tiết kỹ thuật, chỉ hiện khi mở khối. */
  details?: React.ReactNode;
  /** Mục cần người dùng hành động, luôn hiện. */
  actions?: React.ReactNode;
  /** Spec 054 §3c: false = khối của đoạn đã kết thúc (tạm dừng rồi có chỉ dẫn mới), chỉ còn tóm tắt tĩnh. */
  current?: boolean;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const holderLabel = useHolderLabel(viewer);
  const agentName = (ref: string) => refDisplay(ref).label;
  const descendants = descendantRuns(rootRun, runs);
  // Spec 040: hội thoại chính chỉ có việc agent gốc giao trực tiếp; việc agent con giao tiếp nằm trong trao đổi của nó.
  const children = descendants.filter(({ depth }) => depth === 0);
  const treeIds = new Set([rootRun.run_id, ...descendants.map(({ run }) => run.run_id)]);
  const humanTasks = tasks.filter((task) => task.assignee_kind === 'user' && task.source_run_id && treeIds.has(task.source_run_id));
  const openTasks = humanTasks.filter((task) => !CLOSED_TASK_STATUSES.includes(task.status));
  const closedTasks = humanTasks.filter((task) => CLOSED_TASK_STATUSES.includes(task.status));
  const total = children.length + humanTasks.length;
  const done = children.filter(({ run }) => run.status === 'succeeded').length
    + humanTasks.filter((task) => task.status === 'completed').length;
  const tree = [rootRun, ...descendants.map(({ run }) => run)];
  const humanWait = tree.find(isHumanWait);
  // Spec 051: run chờ provider (không có run chờ người): dòng trạng thái hiện "API status: down" + giờ thử lại.
  const providerWait = humanWait ? undefined : tree.find(isProviderWait);
  const approvalRun = tree.find((run) => run.status === 'waiting_human' && run.wait_reason === 'approval' && run.proposal_id);
  const threadChildRuns = new Set(threads.flatMap((thread) => (thread.child_run_id ? [thread.child_run_id] : [])));
  const listedChildren = children.filter(({ run }) => !threadChildRuns.has(run.run_id));

  const name = agentName(rootRun.agent_ref);
  const progress = total ? t('activity.progress', { done, total }) : '';
  const headerTone: Tone = humanWait ? 'waiting' : toneOf(rootRun);
  // Mascot các agent đã được giao việc (mỗi agent một lần, theo thứ tự giao).
  const crew = [...new Set(threads.map((thread) => thread.to_agent_ref))];
  const terminal = ['succeeded', 'failed', 'cancelled'].includes(rootRun.status);
  const waitingThread = threads.find((thread) => thread.status === 'waiting_human');
  /* Có trao đổi giữa agent: tiêu đề nói agent gốc đang/đã làm việc với bao nhiêu agent; dòng phụ nói đang chờ ai (lấy từ
     trao đổi đang chờ, nên phân biệt được "chờ bạn duyệt" với "chờ Lê Chi duyệt"). */
  const teamTitle = threads.length > 0 && !['queued', 'failed', 'cancelled'].includes(rootRun.status)
    ? t(terminal ? 'activity.workedWith' : 'activity.workingWith', { name, count: crew.length })
    : null;
  const teamLatest = teamTitle && !terminal
    ? (waitingThread ? holderLabel(waitingThread) : t('activity.progressShort', { done, total }))
    : null;
  // Spec 054 §3: cây đang chạy (không chờ người/provider) → đọc dòng hoạt động + kế hoạch để biết mục đang chạy.
  const live = current && !terminal && !humanWait && !providerWait
    && tree.some((run) => ['running', 'queued', 'waiting_children'].includes(run.status));
  const activity = useRunActivity(rootRun.run_id, viewer, live, live);
  const planRun = current && rootRun.has_plan ? rootRun : undefined;
  const { plan } = useRunPlan(planRun, viewer, planRun ? runTreeKey(rootRun, runs) : '');
  const items = activity.view?.items ?? [];
  const liveLine = live ? liveStatusLine(items, rootRun, runs, plan, threads, agentName, t) : null;
  const childLines = live ? runningChildLines(items, rootRun, runs, t) : [];
  const endedTitle = crew.length ? t('activity.workedWith', { name, count: crew.length })
    : t('activity.segmentEnded', { name });
  const title = !current ? endedTitle : liveLine ?? teamTitle ??
    (rootRun.status === 'queued' ? t('activity.queued', { name })
      : rootRun.status === 'succeeded' ? (total ? t('activity.coordinated', { total }) : t('activity.done', { name }))
      : rootRun.status === 'failed' ? t('activity.failed', { progress })
      : rootRun.status === 'cancelled' ? t('activity.cancelled', { progress })
      : humanWait?.wait_reason === 'approval' ? t('activity.waitApproval', { progress })
      : humanWait?.wait_reason === 'input' ? t('activity.waitInput', { name: agentName(humanWait.agent_ref), progress })
      : humanWait?.wait_reason === 'access' ? t('activity.waitAccess', { name: agentName(humanWait.agent_ref), progress })
      : humanWait?.wait_reason === 'paused' ? t('activity.paused', { progress })
      : total ? t('activity.coordinating', { name, total, progress })
      : t('activity.working', { name }));

  const taskRow = (task: TaskView) => {
    const tone: Tone = task.status === 'completed' ? 'done'
      : task.status === 'failed' || task.status === 'cancelled' ? 'failed'
      : task.status === 'waiting' ? 'waiting' : 'working';
    return (
      <li key={task.task_id}>
        <button
          type="button"
          onClick={() => onOpenTask?.(task)}
          disabled={!onOpenTask}
          className="flex w-full items-start gap-2 rounded-md px-1.5 py-1 text-left hover:bg-[var(--secondary)] disabled:hover:bg-transparent"
        >
          <span className="mt-[3px] flex flex-none"><StatusIcon tone={tone} /></span>
          <span className="min-w-0 flex-1">
            <span className="flex items-baseline gap-2">
              <span className="flex-none font-medium text-[var(--foreground)]" title={task.assignee_ref}>
                {agentName(task.assignee_ref)}
              </span>
              <span className="truncate text-xs text-[var(--muted-foreground)]">
                {TASK_STATUS_LABEL[task.status]} · {task.objective}
              </span>
            </span>
          </span>
        </button>
      </li>
    );
  };
  const tasksHeading = (
    <li className="px-1.5 pt-1.5 text-xs text-[var(--muted-foreground)]">{t('conversation.humanTasks')}</li>
  );

  return (
    <section aria-label={t('activity.region', { name })} className="text-[13px]">
      <div className="-ml-2 flex items-center gap-2">
        <button
          type="button"
          aria-expanded={expanded}
          onClick={onToggle}
          data-testid="activity-summary"
          className="group flex min-w-0 flex-1 items-center gap-2.5 rounded-lg px-2 py-1.5 text-left text-[var(--muted-foreground)] transition-colors hover:bg-[var(--secondary)] hover:text-[var(--foreground)]"
        >
          <StatusIcon tone={current ? headerTone : 'idle'} size="md" />
          <span data-testid="activity-title"
            className={`min-w-0 truncate ${current && (teamTitle || liveLine || headerTone === 'waiting') ? 'font-medium text-[var(--foreground)]' : ''}`}>{title}</span>
          {current && providerWait && <ProviderDownStatus run={providerWait} className="flex-none" />}
          {crew.length > 0 && (
            <span className="hidden flex-none items-end gap-px sm:flex" aria-hidden="true">
              {crew.map((ref) => <AgentRefAvatar key={ref} agentRef={ref} size={14} />)}
            </span>
          )}
          {current && teamLatest && (
            <span data-testid="activity-latest"
              className={`hidden min-w-0 truncate text-xs sm:inline ${waitingThread?.with_ref === viewer ? 'font-medium text-[var(--amber)]' : ''}`}>
              {teamLatest}
            </span>
          )}
          <MorphIcon
            icon={ChevronDown}
            size={14}
            className={`ml-auto flex-none opacity-60 transition-transform group-hover:opacity-100 ${expanded ? '' : '-rotate-90'}`}
          />
        </button>
        {current && approvalRun && (
          <button
            type="button"
            onClick={() => onOpenApproval(approvalRun.proposal_id!)}
            className="btn primary !h-7 flex-none !px-2.5 text-xs inline-flex items-center gap-1"
          >
            <MorphIcon icon={ShieldCheck} size={12} /> {t('activity.openApproval')}
          </button>
        )}
      </div>

      {/* Việc giao cho người chưa xong: cần người hành động nên luôn hiện. */}
      {current && openTasks.length > 0 && (
        <ul className="ml-[7px] mt-1.5 space-y-0.5 border-l border-[var(--border)] pl-4">
          {tasksHeading}
          {openTasks.map(taskRow)}
        </ul>
      )}

      {expanded && (
        <div className="ml-[7px] mt-1 space-y-2.5 border-l border-[var(--border)] pb-1 pl-5">
          {childLines.length > 0 && (
            <ul aria-label={t('activity.runningNow')} className="space-y-0.5">
              {childLines.map((line) => (
                <li key={line.runId} data-testid="running-child" className="flex items-center gap-2 px-1.5 py-0.5 text-xs">
                  <StatusIcon tone="working" />
                  <span className="min-w-0 truncate">
                    {t('activity.childLine', { name: agentName(line.agentRef), activity: line.text })}
                  </span>
                </li>
              ))}
            </ul>
          )}
          {plan?.approved && <div data-testid="activity-plan"><PlanProgress plan={plan} /></div>}
          {threads.length > 0 && (
            <>
              <p className="flex items-center gap-1.5 text-xs text-[var(--muted-foreground)]">
                <MorphIcon icon={Eye} size={13} className="flex-none" />
                {t('activity.readOnly')}
              </p>
              {threadRows}
            </>
          )}
          {current && (listedChildren.length > 0 || closedTasks.length > 0) && (
            <ul className="space-y-0.5">
              {listedChildren.map(({ run }) => {
                const tone = toneOf(run);
                const summary = isProviderWait(run) ? <ProviderDownStatus run={run} />
                  : run.status === 'waiting_human' && run.wait_reason
                    ? t(`labels.waitReason.${run.wait_reason}`) : t(`labels.runStatus.${run.status}`);
                return (
                  <li key={run.run_id}>
                    <div className="flex items-start gap-2 px-1.5 py-1">
                      <span className="mt-[3px] flex flex-none"><StatusIcon tone={tone} /></span>
                      <span className="min-w-0 flex-1">
                        <span className="flex items-baseline gap-2">
                          <span className="flex-none font-medium text-[var(--foreground)]" title={run.agent_ref}>{agentName(run.agent_ref)}</span>
                          <span className={`truncate text-xs ${tone === 'waiting' ? 'text-[var(--amber)]' : tone === 'failed' ? 'text-[var(--red)]' : 'text-[var(--muted-foreground)]'}`}>
                            {summary}
                          </span>
                        </span>
                      </span>
                    </div>
                  </li>
                );
              })}
              {closedTasks.length > 0 && tasksHeading}
              {closedTasks.map(taskRow)}
            </ul>
          )}
          {details}
        </div>
      )}

      {current && actions && <div className="mt-2 space-y-2">{actions}</div>}
    </section>
  );
}
